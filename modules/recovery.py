"""Local password recovery. An operator issues real-account codes from a terminal."""
import os
import secrets
import sys
import time

import bcrypt

from modules.auth import AuthError, BCRYPT_ROUNDS, validate_password, validate_username


def issue(db, username, *, operator=False):
    username = validate_username(username)
    demo = username.startswith("demo-") and username == os.getenv("ECHOMIND_DEMO_RESET_USER")
    with db.connection(immediate=True) as c:
        user = c.execute("SELECT id FROM users WHERE username=? COLLATE NOCASE AND length(password_hash)>0", (username,)).fetchone()
        if not user:
            if operator:
                raise AuthError("Local account not found.")
            return None
        now = time.time()
        if operator:
            pending = c.execute("SELECT 1 FROM password_resets WHERE user_id=? AND expires>?", (user["id"], now)).fetchone()
            if not pending:
                raise AuthError("Request a password reset in EchoMind first.")
        elif not demo:
            c.execute("""INSERT INTO password_resets VALUES (?,NULL,?,0)
                         ON CONFLICT(user_id) DO UPDATE SET verifier=NULL,expires=excluded.expires,attempts=0
                         WHERE password_resets.expires<=?""", (user["id"], now+600, now))
            return None
        code = f"{secrets.randbelow(1000000):06d}"
        verifier = bcrypt.hashpw(code.encode(), bcrypt.gensalt())
        c.execute("INSERT OR REPLACE INTO password_resets VALUES (?,?,?,0)", (user["id"], verifier, now+600))
        if demo and not operator and sys.stdout.isatty():
            print("Development account recovery code:", code)
        return code


def finish(db, username, code, password, confirmation):
    validate_password(password)
    if password != confirmation:
        raise AuthError("The passwords do not match.")
    with db.connection(immediate=True) as c:
        row = c.execute("""SELECT p.* FROM password_resets p JOIN users u ON u.id=p.user_id
                           WHERE u.username=? COLLATE NOCASE AND p.expires>? AND p.attempts<5""",
                        (username, time.time())).fetchone()
        if row and row["verifier"]:
            if bcrypt.checkpw(code.encode(), row["verifier"]):
                uid = row["user_id"]
                hashed = bcrypt.hashpw(password.encode(), bcrypt.gensalt(BCRYPT_ROUNDS))
                c.execute("UPDATE users SET password_hash=? WHERE id=?", (hashed,uid))
                c.execute("DELETE FROM password_resets WHERE user_id=?", (uid,))
                c.execute("DELETE FROM web_sessions WHERE user_id=?", (uid,))
                c.execute("DELETE FROM auth_attempts WHERE username=?", (username.lower(),))
                return
            c.execute("UPDATE password_resets SET attempts=attempts+1 WHERE user_id=?", (row["user_id"],))
    raise AuthError("Invalid or expired recovery code.")


if __name__ == "__main__":
    from api import db
    if len(sys.argv) != 2 or not sys.stdout.isatty():
        sys.exit("Run in a local terminal: python -m modules.recovery USERNAME")
    print("Recovery code:", issue(db, sys.argv[1], operator=True))
