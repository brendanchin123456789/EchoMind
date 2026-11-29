"""Isolated HTTP/SQLite integration checks; no model or external API calls."""

import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch
from fastapi.testclient import TestClient
import api
from modules.database import Database


class WebAPITests(unittest.TestCase):
    def test_failed_summary_preserves_transcript_and_retry_reuses_session(self):
        with tempfile.TemporaryDirectory() as directory:
            isolated = Database(Path(directory) / "test.db")
            with patch.object(api, "db", isolated), patch.object(
                api, "engine"
            ) as factory, patch.object(
                api,
                "transcribe_audio",
                return_value={
                    "text": "The deadline is Friday.",
                    "language": "en",
                    "duration": 5,
                },
            ):
                api.migrate()
                owner = api.register_user(isolated, "test-user", "testing-password")
                with isolated.connection() as c:
                    c.execute(
                        "INSERT INTO web_jobs(id,user_id,stage) VALUES(?,?,?)",
                        ("test-job", owner["id"], "queued"),
                    )
                media = Path(directory) / "test.wav"
                media.write_bytes(b"synthetic fixture")
                factory.return_value.summarize.side_effect = api.RAGError(
                    "Gemini unavailable"
                )
                api.process("test-job", owner["id"], media, "Test")
                records = isolated.list_sessions(owner["id"])
                self.assertEqual(len(records), 1)
                sid = records[0]["id"]
                self.assertEqual(
                    isolated.get_session(owner["id"], sid)["transcript"],
                    "The deadline is Friday.",
                )
                self.assertFalse(media.exists())
                with isolated.connection() as c:
                    self.assertEqual(
                        c.execute(
                            "SELECT stage FROM web_jobs WHERE id='test-job'"
                        ).fetchone()[0],
                        "failed",
                    )
                factory.return_value.summarize.side_effect = None
                factory.return_value.summarize.return_value = "- Deadline: Friday."
                api.process("test-job", owner["id"], None, "", sid=sid)
                self.assertEqual(len(isolated.list_sessions(owner["id"])), 1)
                self.assertEqual(
                    isolated.get_session(owner["id"], sid)["summary"],
                    "- Deadline: Friday.",
                )

    def test_stream_edit_regenerate_and_stale_writes(self):
        import json
        import uuid
        async def chunks(prompt, deadline):
            for token in ["Friday", " [1]"]:
                yield token, "fixture-model"
        with tempfile.TemporaryDirectory() as directory:
            isolated = Database(Path(directory) / "fixture.db")
            with patch.object(api, "db", isolated), TestClient(api.app, base_url=api.ORIGIN) as client:
                headers = {"Origin": api.ORIGIN, "X-EchoMind-Request": "1"}
                owner = client.post("/api/auth/register", headers=headers, json={"username":"reader","password":"test-password"}).json()
                sid = isolated.create_session(owner["id"], "Test", "Upload", "Friday.")["id"]
                endpoint = f"/api/sessions/{sid}/chat/stream"
                def send(question, **options):
                    response = client.post(endpoint, headers=headers, json={
                        "requestId": uuid.uuid4().hex, "question": question, **options})
                    response.raise_for_status()
                    return [(frame.splitlines()[0][7:], json.loads(frame.splitlines()[1][6:]))
                            for frame in response.text.strip().split("\n\n")]
                rag = api.engine()
                with patch.object(api, "engine", return_value=rag), patch.object(rag, "index_transcript"), patch.object(
                        rag, "prepare_answer", return_value=("prompt",[{"text":"Friday."},{"text":"Unused."}])), patch.object(rag, "stream_text", chunks):
                    events = send("When?")
                    self.assertEqual([k for k, _ in events], ["status","status","delta","delta","complete"])
                    first = events[-1][1]
                    self.assertEqual(first["sources"], [{"text":"Friday.","citation":1}])
                    second = send("Next?", lastId=first["answerId"])[-1][1]
                    self.assertEqual(send("Stale?", lastId=first["answerId"])[-1][0], "error")
                    edited = send("When exactly?", editId=first["userId"], lastId=second["answerId"])[-1][1]
                    regenerated = send("When exactly?", regenerateId=edited["answerId"], lastId=edited["answerId"])[-1][1]
                    self.assertEqual(regenerated["model"], "fixture-model")
                    async def unavailable(prompt, deadline):
                        raise api.GeminiError(503, "Capacity unavailable.")
                        yield
                    with patch.object(rag, "stream_text", unavailable):
                        failed = send("When exactly?", regenerateId=regenerated["answerId"], lastId=regenerated["answerId"])
                        self.assertEqual(failed[-1], ("error", {"code":"provider_busy","message":"AI provider is temporarily busy."}))
                    rows = isolated.get_messages(owner["id"], sid)
                    self.assertEqual([m["content"] for m in rows], ["When exactly?", "Friday [1]"])

    def test_busy_retry_reuses_saved_question(self):
        import json
        import uuid
        with tempfile.TemporaryDirectory() as directory:
            with patch.object(api, "db", Database(Path(directory) / "fixture.db")), TestClient(api.app, base_url=api.ORIGIN) as client:
                headers = {"Origin":api.ORIGIN, "X-EchoMind-Request":"1"}
                uid = client.post("/api/auth/register",headers=headers,json={"username":"reader","password":"test-password"}).json()["id"]
                sid = api.db.create_session(uid,"Example","Upload","Friday.")["id"]
                def ask(**options):
                    return client.post(f"/api/sessions/{sid}/chat/stream", headers=headers,
                        json=dict(question="When?",requestId=uuid.uuid4().hex,**options)).text
                async def offline(*args):
                    raise api.ProviderBusy()
                    yield
                async def online(*args):
                    yield "Friday [1].", "example"
                with patch.object(api.RAGEngine, "stream_text", offline):
                    self.assertIn("provider_busy",ask())
                question_id = api.db.get_messages(uid,sid)[0]["id"]
                with patch.object(api.RAGEngine, "stream_text", online):
                    self.assertIn("complete",ask(retryId=question_id,lastId=question_id))
                    self.assertIn("changed",ask(retryId=question_id,lastId=question_id))
                rows = api.db.get_messages(uid,sid)
                self.assertEqual([m["role"] for m in rows],["user","assistant"])
                self.assertEqual(rows[0]["id"],question_id)

    def test_session_rename_validation_ownership_and_reload(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "library.db"
            with patch.object(api, "db", Database(path)), TestClient(api.app, base_url=api.ORIGIN) as client:
                headers = {"Origin": api.ORIGIN, "X-EchoMind-Request": "1"}
                account = client.post("/api/auth/register", headers=headers,
                                      json={"username":"first","password":"test-password"}).json()
                sid = api.db.create_session(account["id"], "Original", "Upload", "Text.")["id"]
                url = "/api/sessions/" + sid
                self.assertEqual(client.patch(url, headers=headers, json={"pinned":True}).status_code, 200)
                renamed = client.patch(url, headers=headers, json={"title":"  Meeting notes  "})
                self.assertEqual(renamed.json()["title"], "Meeting notes")
                for invalid in ["", "   ", "a" * 201]:
                    self.assertEqual(client.patch(url, headers=headers, json={"title":invalid}).status_code, 422)
                reopened = Database(path).get_session(account["id"], sid)
                self.assertEqual(reopened["title"], "Meeting notes")
                self.assertTrue(reopened["is_pinned"])
                self.assertEqual(client.get(url).json()["title"], client.get("/api/sessions").json()[0]["title"])
                client.post("/api/auth/logout", headers=headers)
                self.assertEqual(client.patch(url, headers=headers, json={"title":"Unauthorized"}).status_code, 401)
                client.post("/api/auth/register", headers=headers, json={"username":"other","password":"test-password"})
                self.assertEqual(client.patch(url, headers=headers, json={"title":"Foreign"}).status_code, 404)
                self.assertEqual(api.db.get_session(account["id"], sid)["title"], "Meeting notes")

    def test_credentials_ownership_chat_and_logout(self):
        with tempfile.TemporaryDirectory() as directory:
            isolated = Database(Path(directory) / "test.db")
            with patch.object(api, "db", isolated), TestClient(
                api.app, base_url=api.ORIGIN
            ) as client:
                headers = {"Origin": api.ORIGIN, "X-EchoMind-Request": "1"}
                self.assertEqual(client.get("/api/sessions").status_code, 401)
                self.assertEqual(
                    client.post(
                        "/api/auth/register",
                        json={"username": "first", "password": "testing-password"},
                    ).status_code,
                    403,
                )
                first = client.post(
                    "/api/auth/register",
                    headers=headers,
                    json={"username": "first", "password": "testing-password"},
                ).json()
                cookie = client.cookies.get("echomind_session")
                record = isolated.create_session(
                    first["id"],
                    "Test recording",
                    "Upload",
                    "The project deadline is Friday.",
                )
                self.assertEqual(
                    client.get("/api/sessions").json()[0]["title"], "Test recording"
                )
                client.post("/api/auth/logout", headers=headers)
                self.assertEqual(client.get("/api/auth/me").status_code, 401)
                self.assertEqual(
                    client.post(
                        "/api/auth/login",
                        headers=headers,
                        json={"username": "first", "password": "wrong"},
                    ).status_code,
                    401,
                )
                second = client.post(
                    "/api/auth/register",
                    headers=headers,
                    json={"username": "second", "password": "testing-password"},
                ).json()
                self.assertNotEqual(first["id"], second["id"])
                self.assertEqual(
                    client.get("/api/sessions/" + record["id"]).status_code, 404
                )
                client.post("/api/auth/logout", headers=headers)
                client.cookies.set("echomind_session", cookie)
                self.assertEqual(client.get("/api/auth/me").status_code, 401)
                client.cookies.clear()
                self.assertEqual(
                    client.post(
                        "/api/auth/login",
                        headers=headers,
                        json={"username": "first", "password": "testing-password"},
                    ).status_code,
                    200,
                )
                with patch.object(api, "engine") as factory:
                    factory.return_value.answer.return_value = {
                        "answer": "Friday [1]",
                        "sources": [{"text": "The project deadline is Friday."}],
                    }
                    payload = {
                        "question": "When is the deadline?",
                        "requestId": "same-request",
                    }
                    endpoint = "/api/sessions/" + record["id"] + "/chat"
                    with patch.object(api, "CHAT_TIMEOUT", 0.05):
                        factory.return_value.index_transcript.side_effect = lambda *args: time.sleep(0.1)
                        expired = client.post(endpoint, headers=headers, json=payload)
                        self.assertEqual(expired.status_code, 504)
                        self.assertIn("timed out", expired.json()["detail"])
                    factory.return_value.index_transcript.side_effect = None
                    self.assertEqual(
                        client.post(
                            endpoint, headers=headers, json=payload
                        ).status_code,
                        200,
                    )
                    self.assertEqual(
                        client.post(
                            endpoint, headers=headers, json=payload
                        ).status_code,
                        200,
                    )
                    self.assertEqual(factory.return_value.answer.call_count, 1)
                    self.assertEqual(
                        len(
                            client.get("/api/sessions/" + record["id"]).json()[
                                "messages"
                            ]
                        ),
                        2,
                    )
                self.assertEqual(
                    client.post(
                        "/api/media",
                        headers=headers,
                        data={"consent": "true"},
                        files={"file": ("bad.exe", b"invalid")},
                    ).status_code,
                    400,
                )


if __name__ == "__main__":
    unittest.main()
