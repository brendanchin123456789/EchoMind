"""Verify hosted identities and map them to local library owners."""

from __future__ import annotations

import json
import os
import sqlite3
import uuid
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from modules.auth import AuthError
from modules.database import Database, utc_now


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        # Credentials belong to the configured endpoint only.
        return None


def configuration() -> dict:
    url = os.getenv("ECHOMIND_AUTH_URL", "").strip().rstrip("/")
    key = os.getenv("ECHOMIND_AUTH_PUBLIC_KEY", "").strip()
    try:
        base = urlsplit(url)
        valid_url = (
            base.scheme == "https" and base.hostname and not base.username
            and not base.password and not base.path and not base.query and not base.fragment
        )
    except ValueError:
        valid_url = False
    # Only the public publishable key is ever passed to the browser.
    if not (valid_url and key.startswith("sb_publishable_")):
        return {}
    return {
        "url": url,
        "key": key,
        "providers": {
            name: os.getenv(f"ECHOMIND_AUTH_{name.upper()}", "").strip() == "1"
            for name in ("google", "apple")
        },
    }


def verify_identity(config: dict, token: str) -> tuple[str, str]:
    if not config or not token or len(token) > 8192 or not token.isascii() or any(c.isspace() for c in token):
        raise AuthError("Sign in again to verify your account.")
    request = Request(config["url"] + "/auth/v1/user", headers={
        "apikey": config["key"], "Authorization": "Bearer " + token,
    })
    try:
        with build_opener(NoRedirect()).open(request, timeout=8) as response:
            profile = json.loads(response.read(1_000_000))
        subject = str(uuid.UUID(profile["id"]))
        if not profile["email_confirmed_at"] or not profile["email"]:
            raise AuthError("Verify your email before opening your workspace.")
    except HTTPError as exc:
        if exc.code in (401, 403):
            raise AuthError("Your sign-in expired. Sign in again.") from None
        raise AuthError("The sign-in service is unavailable. Try again shortly.") from None
    except (URLError, TimeoutError, ValueError, KeyError, TypeError):
        raise AuthError("The sign-in service could not verify your account. Try again.") from None
    return config["url"], subject


def local_owner(
    db: Database, identity: tuple[str, str], *, create: bool = False,
    link_user: dict | None = None,
) -> dict | None:
    """Use the issuer and immutable subject. Email never grants access to a library."""
    with db.connection(immediate=True) as connection:
        existing = connection.execute(
            """SELECT users.id, users.username FROM auth_identities
               JOIN users ON users.id = auth_identities.user_id
               WHERE issuer = ? AND subject = ?""", identity,
        ).fetchone()
        if existing:
            if link_user and existing["id"] != link_user["id"]:
                raise AuthError("That sign-in is already linked to another workspace.")
            return dict(existing)
        if not create and link_user is None:
            return None
        user = link_user
        if user is None:
            user_id = uuid.uuid4().hex
            user = {"id": user_id, "username": f"member-{user_id[:20]}"}
            # A hosted-only account has no local password credential.
            connection.execute(
                "INSERT INTO users (id, username, password_hash, created_at) VALUES (?, ?, ?, ?)",
                (user_id, user["username"], b"", utc_now()),
            )
        try:
            connection.execute(
                "INSERT INTO auth_identities (issuer, subject, user_id) VALUES (?, ?, ?)",
                (*identity, user["id"]),
            )
        except sqlite3.IntegrityError:
            raise AuthError("This workspace already has a linked email account.") from None
        return user
