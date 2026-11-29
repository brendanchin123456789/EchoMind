"""Single-process, loopback React/API server. Run: python api.py."""

import asyncio
from contextlib import asynccontextmanager, contextmanager
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Lock
import hashlib
import json
import os
import logging
import re
import secrets
import time
import uuid

from dotenv import load_dotenv
from fastapi import (
    FastAPI,
    Depends,
    File,
    Form,
    HTTPException,
    Request,
    Response,
    UploadFile,
)
from fastapi.responses import JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from typing import Annotated
from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from modules.auth import authenticate_user, register_user, AuthError
from modules.database import Database, DatabaseError
from modules import recovery
from modules.audio_processor import (
    transcribe_audio,
    processing_workspace,
    download_youtube_audio,
    MediaError,
)
from modules.rag_engine import ProviderBusy, GeminiError, RAGEngine, RAGError
from modules.hosted_auth import local_owner

ROOT = Path(__file__).resolve().parent
load_dotenv(ROOT / ".env", override=True)
DATA = Path(os.getenv("ECHOMIND_DATA_DIR", str(ROOT / "data"))).resolve()
db = Database(os.getenv("ECHOMIND_DB_PATH", str(DATA / "echomind.db")))
ORIGIN = "http://localhost:5173"
GOOGLE_REDIRECT_URI = os.getenv("GOOGLE_REDIRECT_URI", ORIGIN).rstrip("/")
pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="media")
CHAT_TIMEOUT = 165
_session_locks = [Lock() for _ in range(64)]


@contextmanager
def session_lock(sid):
    lock = _session_locks[hash(sid) % len(_session_locks)]
    if not lock.acquire(timeout=5):
        raise HTTPException(503, 'This session is busy. Retry shortly.')
    try:
        yield
    finally:
        lock.release()

media_lock = Lock()


def engine():
    return RAGEngine(
        DATA,
        os.getenv("GEMINI_API_KEY", ""),
        os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite"),
        os.getenv("GEMINI_FALLBACK_MODEL", ""),
        os.getenv("OLLAMA_FALLBACK_MODEL", ""),
        os.getenv("OLLAMA_BASE_URL", "http://localhost:11434"),
    )


def migrate():
    with db.connection() as c:
        c.executescript("""
        CREATE TABLE IF NOT EXISTS web_sessions(token TEXT PRIMARY KEY,user_id TEXT NOT NULL,expires REAL NOT NULL);
        CREATE TABLE IF NOT EXISTS password_resets(user_id TEXT PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE, verifier BLOB, expires REAL NOT NULL, attempts INTEGER NOT NULL);
        CREATE TABLE IF NOT EXISTS web_jobs(id TEXT PRIMARY KEY,user_id TEXT NOT NULL,stage TEXT NOT NULL,session_id TEXT,error TEXT NOT NULL DEFAULT '');
        CREATE TABLE IF NOT EXISTS web_chat_requests(id TEXT NOT NULL,user_id TEXT NOT NULL,session_id TEXT NOT NULL,question TEXT NOT NULL,result TEXT NOT NULL,PRIMARY KEY(user_id,id));
        """)
        if "started_at" not in {r["name"] for r in c.execute("PRAGMA table_info(web_jobs)")}:
            c.execute("ALTER TABLE web_jobs ADD COLUMN started_at REAL")
        c.execute(
            "UPDATE web_jobs SET stage='failed',error='Processing was interrupted. Retry the saved transcript or upload again.' WHERE stage NOT IN ('complete','failed')"
        )


@asynccontextmanager
async def lifespan(app):
    migrate()
    yield
    pool.shutdown(wait=True)


app = FastAPI(lifespan=lifespan)


@app.middleware("http")
async def origin_guard(request, call_next):
    try:
        if int(request.headers.get("content-length", "0")) > 501 * 1024 * 1024:
            return JSONResponse(
                {"detail": "The recording exceeds 500 MB."}, status_code=413
            )
    except ValueError:
        return JSONResponse({"detail": "Invalid content length."}, status_code=400)
    if request.headers.get("host") != ORIGIN.split("://", 1)[1]:
        return JSONResponse({"detail": "Invalid host."}, status_code=403)
    if request.method not in ("GET", "HEAD", "OPTIONS"):
        if (
            request.headers.get("origin") != ORIGIN
            or request.headers.get("x-echomind-request") != "1"
        ):
            return JSONResponse({"detail": "Invalid request origin."}, status_code=403)
    response = await call_next(request)
    response.headers["Cache-Control"] = (
        "no-store" if request.url.path.startswith("/api") else "no-cache"
    )
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response


for error_type in (AuthError, DatabaseError, MediaError, RAGError):

    async def safe_error(request, exc):
        status = 503 if isinstance(exc, ProviderBusy) else getattr(exc, "status", 400)
        return JSONResponse({"detail": str(exc)}, status_code=status)

    app.add_exception_handler(error_type, safe_error)


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def user(request: Request):
    token = request.cookies.get("echomind_session", "")
    with db.connection() as c:
        row = c.execute(
            "SELECT users.id,users.username FROM web_sessions JOIN users ON users.id=web_sessions.user_id WHERE token=? AND expires>?",
            (digest(token), time.time()),
        ).fetchone()
    if not row:
        raise HTTPException(401, "Please sign in again.")
    return dict(row)


def login_response(owner, response, request):
    token = secrets.token_urlsafe(32)
    with db.connection() as c:
        c.execute(
            "DELETE FROM web_sessions WHERE expires<? OR token=?",
            (time.time(), digest(request.cookies.get("echomind_session", ""))),
        )
        c.execute(
            "INSERT INTO web_sessions VALUES(?,?,?)",
            (digest(token), owner["id"], time.time() + 86400),
        )
    response.set_cookie(
        "echomind_session",
        token,
        httponly=True,
        samesite="strict",
        secure=ORIGIN.startswith("https:"),
        max_age=86400,
    )
    return owner


class Credentials(BaseModel):
    username: str = Field(min_length=1, max_length=32)
    password: str = Field(min_length=1, max_length=128)


@app.post("/api/auth/login")
def login(body: Credentials, response: Response, request: Request):
    owner = authenticate_user(db, body.username, body.password)
    if not owner:
        raise HTTPException(401, "Incorrect username or password.")
    return login_response(owner, response, request)


@app.post("/api/auth/register")
def register(body: Credentials, response: Response, request: Request):
    return login_response(
        register_user(db, body.username, body.password), response, request
    )


@app.get("/api/auth/me")
def me(owner=Depends(user)):
    return owner


@app.post("/api/auth/logout")
def logout(request: Request, response: Response):
    with db.connection() as c:
        c.execute(
            "DELETE FROM web_sessions WHERE token=?",
            (digest(request.cookies.get("echomind_session", "")),),
        )
    response.delete_cookie("echomind_session")
    return {"ok": True}


@app.get("/api/config")
def config():
    configured = bool(os.getenv("GOOGLE_CLIENT_SECRET")) and GOOGLE_REDIRECT_URI == ORIGIN
    return {"googleClientId": os.getenv("GOOGLE_CLIENT_ID", "") if configured else ""}


class ResetStart(BaseModel):
    username: str = Field(min_length=3, max_length=32)


class ResetFinish(ResetStart):
    code: str = Field(pattern=r"^[0-9]{6}$")
    password: str = Field(min_length=8, max_length=72)
    confirmation: str = Field(max_length=72)


@app.post("/api/auth/reset/request")
def request_reset(body: ResetStart):
    return {"demoCode": recovery.issue(db, body.username)}


@app.post("/api/auth/reset/confirm")
def confirm_reset(body: ResetFinish):
    recovery.finish(db, body.username, body.code, body.password, body.confirmation)
    return {"ok": True}


class GoogleCode(BaseModel):
    code: str = Field(min_length=1, max_length=4096)


@app.post("/api/auth/google")
def google_login(body: GoogleCode, request: Request, response: Response):
    import requests
    from google.oauth2 import id_token
    from google.auth.transport.requests import Request as GoogleRequest

    client_id, secret = os.getenv("GOOGLE_CLIENT_ID"), os.getenv("GOOGLE_CLIENT_SECRET")
    if not client_id or not secret:
        raise HTTPException(
            503, "Configure the Google OAuth client in the local .env file first."
        )
    try:
        result = requests.post(
            "https://oauth2.googleapis.com/token",
            data={
                "code": body.code,
                "client_id": client_id,
                "client_secret": secret,
                "redirect_uri": GOOGLE_REDIRECT_URI,
                "grant_type": "authorization_code",
            },
            timeout=15,
        )
        result.raise_for_status()
        identity = id_token.verify_oauth2_token(
            result.json()["id_token"], GoogleRequest(), client_id
        )
        if not identity.get("email_verified"):
            raise ValueError("Unverified identity")
    except Exception:
        raise HTTPException(
            401, "Google could not verify this sign-in. Please try again."
        ) from None
    owner = local_owner(
        db, ("https://accounts.google.com", identity["sub"]), create=True
    )
    return login_response(owner, response, request)


def owned(owner, sid):
    record = db.get_session(owner["id"], sid)
    if not record:
        raise HTTPException(404, "Session not found.")
    return record


def dto(record, messages=None):
    return {
        **record,
        "source": record["source_type"],
        "date": record["created_at"][:10],
        "duration": f"{round(record['duration_seconds']/60)} min",
        "words": f"{record['word_count']:,}",
        "pinned": bool(record["is_pinned"]),
        "messages": [
            {
                "id": m["id"],
                "role": m["role"],
                "text": m["content"],
                "sources": cited_sources(m["content"], m["sources"]),
                "source": "\n\n".join(s["text"] for s in m["sources"]),
            }
            for m in (messages or [])
        ],
    }


@app.get("/api/sessions")
def sessions(owner=Depends(user)):
    return [dto(r) for r in db.list_sessions(owner["id"])]


@app.get("/api/sessions/{sid}")
def session(sid: str, owner=Depends(user)):
    return dto(owned(owner, sid), db.get_messages(owner["id"], sid))


class Pin(BaseModel):
    model_config = ConfigDict(extra="forbid")
    pinned: bool


class RenameSession(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]


@app.patch("/api/sessions/{sid}")
def update_session(sid: str, body: Pin | RenameSession, owner=Depends(user)):
    owned(owner, sid)
    if isinstance(body, RenameSession):
        db.rename_session(owner["id"], sid, body.title)
        return {"ok": True, "title": body.title}
    db.set_session_pinned(owner["id"], sid, body.pinned)
    return {"ok": True}


@app.delete("/api/sessions/{sid}")
def delete(sid: str, owner=Depends(user)):
    with session_lock(sid):
        owned(owner, sid)
        with db.connection() as c:
            running = c.execute(
                "SELECT 1 FROM web_jobs WHERE session_id=? AND stage NOT IN ('complete','failed')",
                (sid,),
            ).fetchone()
        if running:
            raise HTTPException(
                409, "Wait for processing to finish before deleting this session."
            )
        engine().delete_index(owner["id"], sid)
        db.delete_session(owner["id"], sid)
        with db.connection() as c:
            c.execute(
                "DELETE FROM web_chat_requests WHERE user_id=? AND session_id=?",
                (owner["id"], sid),
            )
            c.execute(
                "DELETE FROM web_jobs WHERE user_id=? AND session_id=?",
                (owner["id"], sid),
            )
    return {"ok": True}


def stage(jid, value, sid=None, error=""):
    with db.connection() as c:
        if "started_at" not in {r["name"] for r in c.execute("PRAGMA table_info(web_jobs)")}:
            c.execute("ALTER TABLE web_jobs ADD COLUMN started_at REAL")
        c.execute(
            "UPDATE web_jobs SET stage=?,session_id=COALESCE(?,session_id),error=? WHERE id=?",
            (value, sid, error, jid),
        )


def process(jid, uid, path, title, url="", sid=None):
    try:
        if not sid:
            stage(jid, "preparing")
            with processing_workspace(DATA / "tmp") as work:
                if url:
                    path, video_title, _ = download_youtube_audio(url, work)
                    title = title or video_title
                stage(jid, "transcribing")
                result = transcribe_audio(path, DATA / "models")
                record = db.create_session(
                    uid,
                    title or "Untitled recording",
                    "YouTube" if url else "Upload",
                    result["text"],
                    language=result["language"],
                    duration=result["duration"],
                )
                sid = record["id"]
        else:
            record = db.get_session(uid, sid)
            if not record:
                raise DatabaseError("Session unavailable.")
        stage(jid, "indexing", sid)
        rag = engine()
        rag.index_transcript(uid, sid, record["transcript"])
        stage(jid, "summarizing")
        db.update_summary(uid, sid, rag.summarize(record["transcript"]))
        stage(jid, "complete")
    except (MediaError, RAGError, DatabaseError) as exc:
        stage(jid, "failed", sid, str(exc))
    except Exception:
        stage(
            jid,
            "failed",
            sid,
            "Processing failed. Your saved transcript is preserved; retry or check local dependencies.",
        )
    finally:
        if path and not url:
            path.unlink(missing_ok=True)


@app.post("/api/media")
def media(
    file: UploadFile | None = File(None),
    title: str = Form(""),
    url: str = Form(""),
    consent: bool = Form(False),
    requestId: str = Form(""),
    owner=Depends(user),
):
    with media_lock:
        return submit_media(file, title, url, consent, requestId, owner)


def submit_media(file, title, url, consent, requestId, owner):
    if not consent:
        raise HTTPException(400, "Confirm permission to process this recording.")
    if not file and not url:
        raise HTTPException(400, "Choose a recording.")
    if len(title) > 200:
        raise HTTPException(400, "Title is too long.")
    if url:
        from modules.audio_processor import validate_youtube_url

        url = validate_youtube_url(url)
    with db.connection() as c:
        count = c.execute(
            "SELECT COUNT(*) FROM web_jobs WHERE stage NOT IN ('complete','failed')"
        ).fetchone()[0]
    if count >= 4:
        raise HTTPException(
            429, "The processing queue is full. Wait for a recording to finish."
        )
    try:
        jid = uuid.UUID(requestId).hex if requestId else uuid.uuid4().hex
    except ValueError:
        raise HTTPException(400, "Invalid request identifier.") from None
    with db.connection(immediate=True) as c:
        previous = c.execute(
            "SELECT user_id FROM web_jobs WHERE id=?", (jid,)
        ).fetchone()
        if previous:
            if previous["user_id"] != owner["id"]:
                raise HTTPException(409, "Request identifier already used.")
            return {"id": jid}
    path = None
    if file:
        suffix = Path(file.filename or "").suffix.lower()
        if suffix not in (".mp3", ".mp4", ".webm", ".wav", ".ogg"):
            raise HTTPException(400, "Unsupported recording format.")
        folder = DATA / "uploads"
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / (jid + suffix)
        try:
            size = 0
            with path.open("wb") as target:
                while chunk := file.file.read(1024 * 1024):
                    size += len(chunk)
                    if size > 500 * 1024 * 1024:
                        raise HTTPException(413, "The recording exceeds 500 MB.")
                    target.write(chunk)
            if not size:
                raise HTTPException(400, "The recording is empty.")
        except Exception:
            path.unlink(missing_ok=True)
            raise
        finally:
            file.file.close()
    with db.connection() as c:
        c.execute(
            "INSERT INTO web_jobs(id,user_id,stage,started_at) VALUES(?,?,?,unixepoch())",
            (jid, owner["id"], "queued"),
        )
    pool.submit(process, jid, owner["id"], path, title, url)
    return {"id": jid}


@app.get("/api/jobs/{jid}")
def job(jid: str, owner=Depends(user)):
    with db.connection() as c:
        row = c.execute(
            "SELECT * FROM web_jobs WHERE id=? AND user_id=?", (jid, owner["id"])
        ).fetchone()
    if not row:
        raise HTTPException(404, "Job not found.")
    return dict(row)


@app.get("/api/jobs")
def jobs(owner=Depends(user)):
    with db.connection() as c:
        rows = c.execute(
            "SELECT * FROM web_jobs WHERE user_id=? AND stage NOT IN ('complete','failed')",
            (owner["id"],),
        ).fetchall()
    return [dict(row) for row in rows]


@app.post("/api/sessions/{sid}/summary")
def retry_summary(sid: str, owner=Depends(user)):
    owned(owner, sid)
    jid = uuid.uuid4().hex
    with db.connection() as c:
        existing = c.execute(
            "SELECT id FROM web_jobs WHERE user_id=? AND session_id=? AND stage NOT IN ('complete','failed')",
            (owner["id"], sid),
        ).fetchone()
        if existing:
            return {"id": existing["id"]}
        c.execute(
            "INSERT INTO web_jobs(id,user_id,stage,session_id,started_at) VALUES(?,?,?,?,unixepoch())",
            (jid, owner["id"], "queued", sid),
        )
    pool.submit(process, jid, owner["id"], None, "", "", sid)
    return {"id": jid}


class Question(BaseModel):
    question: str = Field(min_length=1, max_length=2000)
    requestId: str = Field(min_length=1, max_length=64)


@app.post("/api/sessions/{sid}/chat")
async def chat(sid: str, body: Question, owner=Depends(user)):
    deadline = time.monotonic() + CHAT_TIMEOUT
    try:
        return await asyncio.wait_for(asyncio.to_thread(chat_exchange, sid, body, owner, deadline), CHAT_TIMEOUT)
    except asyncio.TimeoutError:
        raise HTTPException(504, "Chat timed out while searching the transcript or contacting Gemini. Please retry.") from None


def chat_exchange(sid, body, owner, deadline):
    def check_deadline():
        if time.monotonic() >= deadline:
            raise HTTPException(504, "Chat timed out. Please retry.")

    check_deadline()
    with session_lock(sid):
        record = owned(owner, sid)
        with db.connection() as c:
            prior = c.execute(
                "SELECT * FROM web_chat_requests WHERE user_id=? AND id=?",
                (owner["id"], body.requestId),
            ).fetchone()
        if prior:
            if prior["session_id"] != sid or prior["question"] != body.question:
                raise HTTPException(409, "Request identifier already used.")
            return json.loads(prior["result"])
        rag = engine()
        rag.index_transcript(owner["id"], sid, record["transcript"])
        check_deadline()
        result = rag.answer(
            owner["id"], sid, body.question, db.get_messages(owner["id"], sid)
        )
        check_deadline()
        # Persist the exchange and its deduplication record in the same transaction.
        from modules.database import utc_now

        with db.connection(immediate=True) as c:
            db._require_owner(c, owner["id"], sid)
            c.executemany(
                "INSERT INTO chat_messages(session_id,user_id,role,content,sources_json,created_at) VALUES(?,?,?,?,?,?)",
                [
                    (sid, owner["id"], "user", body.question, "[]", utc_now()),
                    (
                        sid,
                        owner["id"],
                        "assistant",
                        result["answer"],
                        json.dumps(result["sources"]),
                        utc_now(),
                    ),
                ],
            )
            c.execute(
                "INSERT INTO web_chat_requests VALUES(?,?,?,?,?)",
                (body.requestId, owner["id"], sid, body.question, json.dumps(result)),
            )
        return result


def cited_sources(answer, sources):
    cited = {int(i) for i in re.findall(r"\[(\d+)\]", answer)}
    return [dict(source, citation=source.get("citation", i))
            for i, source in enumerate(sources, 1) if source.get("citation", i) in cited]


class StreamQuestion(Question):
    editId: int | None = None
    retryId: int | None = None
    regenerateId: int | None = None
    lastId: int | None = None


@app.post("/api/sessions/{sid}/chat/stream")
async def stream_chat(sid: str, body: StreamQuestion, owner=Depends(user)):
    uid = owner["id"]
    record = owned(owner, sid)
    question = body.question.strip()
    if not question or sum(i is not None for i in (body.editId, body.regenerateId, body.retryId)) > 1:
        raise HTTPException(400, "Invalid chat request.")

    cache_id = "stream:" + body.requestId
    signature = json.dumps([question, body.lastId, body.editId, body.regenerateId, body.retryId])

    def event(kind, **values):
        return f"event: {kind}\ndata: {json.dumps(values)}\n\n"

    async def events():
        from modules.database import utc_now
        from modules.rag_engine import NO_EVIDENCE
        lock = _session_locks[hash(sid) % len(_session_locks)]
        if not lock.acquire(blocking=False):
            yield event("error", message="This session is busy. Retry shortly.")
            return
        try:
            async with asyncio.timeout(CHAT_TIMEOUT):
                deadline = time.monotonic() + CHAT_TIMEOUT
                history = db.get_messages(uid, sid)
                last = history[-1]["id"] if history else None
                with db.connection(immediate=True) as c:
                    prior = c.execute("SELECT * FROM web_chat_requests WHERE user_id=? AND id=?", (uid, cache_id)).fetchone()
                    if prior:
                        if prior["session_id"] != sid or prior["question"] != signature:
                            raise RAGError("Request identifier already used.")
                        cached = json.loads(prior["result"])
                    else:
                        cached = None
                if cached:
                    yield event("complete", **cached)
                    return
                if body.lastId != last:
                    raise RAGError("Conversation changed. Reopen this recording to refresh it.")
                if body.retryId is not None and (last != body.retryId or history[-1]["role"] != "user" or history[-1]["content"] != question):
                    raise RAGError("Only the latest unanswered question can be retried.")
                target = body.retryId or body.editId
                if body.regenerateId is not None:
                    if last != body.regenerateId or len(history) < 2 or history[-1]["role"] != "assistant" or history[-2]["role"] != "user" or history[-2]["content"] != question:
                        raise RAGError("Only the latest answer can be regenerated.")
                    target = history[-2]["id"]
                if target is not None:
                    if not any(m["role"] == "user" and m["id"] == target for m in history):
                        raise RAGError("Original question no longer exists.")
                    history = [m for m in history if m["id"] < target]
                if body.regenerateId is not None or body.retryId is not None:
                    # Keep the last complete reply until its replacement is ready.
                    question_id = target
                else:
                    with db.connection(immediate=True) as c:
                        db._require_owner(c, uid, sid)
                        if target is not None:
                            c.execute("DELETE FROM chat_messages WHERE user_id=? AND session_id=? AND id>=?", (uid, sid, target))
                            c.execute("DELETE FROM web_chat_requests WHERE user_id=? AND session_id=?", (uid, sid))
                        question_id = c.execute("INSERT INTO chat_messages(user_id,session_id,role,content,created_at) VALUES(?,?,'user',?,?)",
                                                (uid,sid,question,utc_now())).lastrowid
                yield event("status", label="Searching transcript…", userId=question_id)
                rag = engine()
                prompt, sources = await asyncio.to_thread(
                    rag.prepare_answer, uid, sid, question, history, transcript=record["transcript"]
                )
                answer = ""
                model = None
                if sources:
                    yield event("status", label="Generating…")
                    async for delta, model in rag.stream_text(prompt, deadline):
                        answer += delta
                        yield event("delta", text=delta)
                result = rag.validate_answer(answer.strip() or NO_EVIDENCE, sources)
                result["sources"] = cited_sources(result["answer"], result["sources"])
                with db.connection(immediate=True) as c:
                    db._require_owner(c, uid, sid)
                    if body.regenerateId is not None:
                        c.execute("DELETE FROM chat_messages WHERE user_id=? AND session_id=? AND id=?",
                                  (uid, sid, body.regenerateId))
                        c.execute("DELETE FROM web_chat_requests WHERE user_id=? AND session_id=?", (uid, sid))
                    answer_id = c.execute("INSERT INTO chat_messages(user_id,session_id,role,content,sources_json,created_at) VALUES(?,?,'assistant',?,?,?)",
                                          (uid,sid,result["answer"],json.dumps(result["sources"]),utc_now())).lastrowid
                    result.update(model=model, userId=question_id, answerId=answer_id)
                    c.execute("INSERT INTO web_chat_requests VALUES(?,?,?,?,?)",(cache_id,uid,sid,signature,json.dumps(result)))
                logging.getLogger("uvicorn.error").info("Chat completed; model=%s", model)
                yield event("complete", **result)
        except (TimeoutError, ProviderBusy):
            yield event("error", code="provider_busy", message="AI provider is temporarily busy.")
        except GeminiError as exc:
            if exc.status in (429, 503, 504):
                yield event("error", code="provider_busy", message="AI provider is temporarily busy.")
            else:
                yield event("error", message=str(exc))
        except (RAGError, DatabaseError) as exc:
            yield event("error", message=str(exc))
        except Exception:
            logging.getLogger("uvicorn.error").exception("Chat stream interrupted")
            yield event("error", message="EchoMind could not complete this reply.")
        finally:
            lock.release()

    return StreamingResponse(events(), media_type="text/event-stream",
                             headers={"X-Accel-Buffering":"no", "Cache-Control":"no-store"})


@app.get("/api/health")
def health():
    return {"status": "ok"}


app.mount(
    "/",
    StaticFiles(directory=ROOT / "frontend/auth/web-dist", html=True),
    name="frontend",
)
if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="127.0.0.1", port=5173)
