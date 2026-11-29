"""Streamlit interaction regressions with isolated storage and stubbed AI/media.

These tests never load .env, read a real user database, download models or make
network requests. They exercise the UI against real SQLite persistence.
"""
from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from streamlit.testing.v1 import AppTest

from modules.auth import register_user
from modules.database import Database
from modules.rag_engine import RAGError

ROOT = Path(__file__).resolve().parents[1]


class AppTests(unittest.TestCase):
    def setUp(self) -> None:
        scratch = ROOT / "data" / "tmp"
        scratch.mkdir(parents=True, exist_ok=True)
        self.temporary = tempfile.TemporaryDirectory(prefix="app-test-", dir=scratch)
        self.data = Path(self.temporary.name)
        self.db_path = self.data / "test.db"
        self.environment = patch.dict(os.environ, {
            "ECHOMIND_DATA_DIR": str(self.data),
            "ECHOMIND_DB_PATH": str(self.db_path),
            "GEMINI_API_KEY": "unit-test-placeholder-not-a-key",
            "GEMINI_MODEL": "unit-test-model",
        })
        self.environment.start()
        self.dotenv = patch("dotenv.load_dotenv", return_value=False)
        self.dotenv.start()
        self.rag = MagicMock()
        self.rag.summarize.return_value = "## Overview\n- A test summary."
        self.rag.answer.return_value = {
            "answer": "The release is Friday. [1]",
            "sources": [{"id": "chunk-0", "text": "The release is Friday."}],
        }
        self.rag_factory = patch("modules.rag_engine.RAGEngine", return_value=self.rag)
        self.rag_factory.start()
        self.download = patch("modules.audio_processor.download_youtube_audio", side_effect=self.fake_download)
        self.download.start()
        self.transcribe = patch("modules.audio_processor.transcribe_audio", return_value={
            "text": "The release is Friday. Mae will prepare the announcement.",
            "language": "en", "duration": 12.5,
        })
        self.transcribe.start()
        self.db = Database(self.db_path)
        self.auth_renderer = patch('modules.login_component.render_auth', return_value=None)
        self.auth = self.auth_renderer.start()

    def tearDown(self) -> None:
        self.auth_renderer.stop()
        self.transcribe.stop()
        self.download.stop()
        self.rag_factory.stop()
        self.dotenv.stop()
        self.environment.stop()
        self.temporary.cleanup()

    @staticmethod
    def fake_download(url: str, workspace: Path) -> tuple[Path, str, float]:
        path = workspace / "test.wav"
        path.write_bytes(b"fake local audio; transcription is mocked")
        return path, "Planning discussion", 12.5

    def app(self) -> AppTest:
        app = AppTest.from_file(str(ROOT / "app.py"), default_timeout=15).run()
        self.assert_clean(app)
        return app

    def assert_clean(self, app: AppTest) -> None:
        self.assertEqual(len(app.exception), 0, [item.value for item in app.exception])

    @staticmethod
    def button(app: AppTest, label: str):
        return next(button for button in app.button if button.label == label)

    def submit_auth(self, app: AppTest, action: str, **fields) -> None:
        # AppTest runs Python only. Simulate a single browser component submit event.
        self.auth.side_effect = [{"id": "test-request", "action": action, **fields}, None]
        try:
            app.run()
        finally:
            self.auth.side_effect = None
        self.assert_clean(app)

    def login(self, app: AppTest, username: str, password: str = "correct password") -> None:
        self.submit_auth(app, "local-login", username=username, password=password)

    def test_registration_login_and_theme_survive_auth_transitions(self) -> None:
        app = self.app()
        self.auth.assert_called_once()
        self.assertEqual(len(app.toggle), 0)
        self.submit_auth(app, "local-signup", username="NewUser",
                         password="correct password", confirmation="correct password")
        self.assertEqual(app.session_state["user"]["username"], "NewUser")

        self.assertEqual(len(app.toggle), 1)
        app.toggle(key='theme_toggle').set_value(True).run()
        self.assertTrue(app.session_state["dark_mode"])
        self.assertIn("Upload Media", [tab.label for tab in app.tabs])
        app.toggle(key='theme_toggle').set_value(False).run()
        self.assertFalse(app.session_state['dark_mode'])
        app.toggle(key='theme_toggle').set_value(True).run()
        self.auth.reset_mock()
        self.button(app, "Sign out").click().run()
        self.assertIsNone(app.session_state["user"])
        self.auth.assert_called_once()
        self.assertTrue(app.session_state["dark_mode"])
        self.assertEqual(len(app.toggle), 0)
        self.assertTrue(any('color-scheme:light' in item.proto.body for item in app.get('html')))
        self.login(app, "newuser", "incorrect password")
        self.assertIsNone(app.session_state["user"])
        self.assertIn("incorrect", app.session_state["auth_response"]["error"])
        self.login(app, "newuser")
        self.assertEqual(app.session_state["user"]["username"], "NewUser")

    def test_hosted_identity_links_only_after_valid_local_sign_in(self) -> None:
        owner = register_user(self.db, 'LibraryOwner', 'correct password')
        record = self.db.create_session(owner['id'], 'Saved lecture', 'Upload Media', 'Test transcript')
        identity = ('https://auth.example.test', '40d02ed2-0718-4b91-819b-c36b36ea7275')
        with patch('modules.hosted_auth.verify_identity', return_value=identity):
            app = self.app()
            self.submit_auth(app, 'hosted-login', token='test-token')
            self.assertTrue(app.session_state['auth_response']['chooseAccount'])
            self.submit_auth(app, 'hosted-link', token='test-token',
                             username='LibraryOwner', password='incorrect password')
            self.assertIsNone(app.session_state['user'])
            self.submit_auth(app, 'hosted-link', token='test-token',
                             username='LibraryOwner', password='correct password')
            self.assertEqual(app.session_state['user']['id'], owner['id'])
            self.assertIsNotNone(app.button(key='history_' + record['id']))
            self.button(app, 'Sign out').click().run()
            self.submit_auth(app, 'hosted-login', token='test-token')
            self.assertEqual(app.session_state['user']['id'], owner['id'])

    def test_transcript_survives_theme_switch_and_escapes_html(self) -> None:
        user = register_user(self.db, 'Reader', 'correct password')
        transcript = 'The equation is x < y.\n<script>alert("sample")</script>'
        record = self.db.create_session(user['id'], 'Lecture', 'Upload Media', transcript, '- Summary')
        app = self.app()
        self.login(app, 'Reader')
        app.button(key='history_' + record['id']).click().run()
        for dark in (True, False):
            app.toggle(key='theme_toggle').set_value(dark).run()
            self.assert_clean(app)
            self.assertEqual(app.session_state['dark_mode'], dark)
            body = next(item.proto.body for item in app.get('html') if 'class="transcript-content"' in item.proto.body)
            self.assertIn('x &lt; y.', body)
            self.assertIn('&lt;script&gt;', body)
            self.assertNotIn('<script>', body)
            self.assertEqual(self.db.get_session(user['id'], record['id'])['transcript'], transcript)

    def test_history_tolerates_metadata_from_before_pin_feature(self) -> None:
        user = register_user(self.db, 'Alice', 'correct password')
        session = self.db.create_session(user['id'], 'Older recording', 'Upload Media', 'Saved transcript.')
        original_list = Database.list_sessions

        def old_metadata(database, *args, **kwargs):
            records = original_list(database, *args, **kwargs)
            for record in records:
                record.pop('is_pinned', None)
            return records

        with patch.object(Database, 'list_sessions', old_metadata):
            app = self.app()
            self.login(app, 'Alice')
            app.button(key='history_' + session['id']).click().run()
            self.assert_clean(app)
            self.assertEqual(app.session_state['active_id'], session['id'])

    def test_session_menu_pin_cancel_and_delete(self) -> None:
        user = register_user(self.db, 'Alice', 'correct password')
        older = self.db.create_session(user['id'], 'Earlier recording', 'Upload Media', 'Earlier transcript.')
        newer = self.db.create_session(user['id'], 'Latest recording', 'Upload Media', 'Latest transcript.')
        self.db.add_exchange(user['id'], older['id'], 'Question', 'Answer', [])
        app = self.app()
        self.login(app, 'Alice')
        app.button(key='pin_' + older['id']).click().run()
        self.assert_clean(app)
        self.assertEqual(self.db.list_sessions(user['id'])[0]['id'], older['id'])
        self.assertEqual(app.button(key='pin_' + older['id']).label, 'Unpin session')
        app.button(key='pin_' + older['id']).click().run()
        self.assertEqual(self.db.list_sessions(user['id'])[0]['id'], newer['id'])
        app.button(key='history_' + older['id']).click().run()
        app.button(key='delete_' + older['id']).click().run()
        app.button(key='cancel_delete').click().run()
        self.assertIsNotNone(self.db.get_session(user['id'], older['id']))
        self.rag.delete_index.assert_not_called()
        app.button(key='delete_' + older['id']).click().run()
        self.rag.delete_index.side_effect = RAGError('Could not remove the index.')
        app.button(key='confirm_delete').click().run()
        self.assertIsNotNone(self.db.get_session(user['id'], older['id']))
        self.assertTrue(any('could not be deleted' in item.value for item in app.error))
        self.rag.delete_index.side_effect = None
        app.button(key='confirm_delete').click().run()
        self.assert_clean(app)
        self.rag.delete_index.assert_called_with(user['id'], older['id'])
        self.assertEqual(self.rag.delete_index.call_count, 2)
        self.assertIsNone(self.db.get_session(user['id'], older['id']))
        self.assertIsNotNone(self.db.get_session(user['id'], newer['id']))
        self.assertIsNone(app.session_state['active_id'])

    def test_history_reloads_messages_and_rejects_other_users_session(self) -> None:
        alice = register_user(self.db, "Alice", "correct password")
        bob = register_user(self.db, "Bob", "correct password")
        session = self.db.create_session(alice["id"], "Alice private recording", "Upload Media",
                                         "Private transcript for Alice.", "Private summary for Alice.")
        self.db.add_exchange(alice["id"], session["id"], "Private question?", "Private answer. [1]",
                             [{"text": "Private transcript for Alice."}])
        bob_session = self.db.create_session(bob["id"], "Bob recording", "Upload Media", "Bob transcript.", "Bob summary.")
        app = self.app()
        self.login(app, "Alice")
        app.button(key="history_" + session["id"]).click().run()
        self.assert_clean(app)
        self.assertEqual(app.session_state["active_id"], session["id"])
        self.assertEqual(len(app.chat_message), 2)
        self.assertTrue(any("Private answer" in item.value for item in app.markdown))
        self.button(app, "New session").click().run()
        app.button(key="history_" + session["id"]).click().run()
        self.assertEqual(len(app.chat_message), 2)
        self.button(app, "Sign out").click().run()
        self.login(app, "Bob")
        self.assertIn("history_" + bob_session["id"], [button.key for button in app.button])
        self.assertNotIn("history_" + session["id"], [button.key for button in app.button])
        # A stale or tampered session selector must not load another account's data.
        app.session_state["active_id"] = session["id"]
        app.run()
        self.assert_clean(app)
        self.assertIsNone(app.session_state["active_id"])
        self.assertEqual(len(app.chat_message), 0)
        self.assertFalse(any("Private" in item.value for item in app.markdown))
        self.rag.index_transcript.assert_not_called()

    def test_cloud_timeout_keeps_transcript_and_retry_saves_summary(self) -> None:
        user = register_user(self.db, "Alice", "correct password")
        app = self.app()
        self.login(app, "Alice")
        self.rag.summarize.side_effect = [RAGError("Gemini timed out. Please try again."), "## Overview\n- Recovered summary."]
        app.text_input(key="url_youtube").input("https://www.youtube.com/watch?v=dQw4w9WgXcQ")
        app.text_input(key="title_youtube").input("Release planning")
        app.run()
        app.checkbox(key='consent_youtube').check().run()
        app.button(key="process_youtube").click().run()
        self.assert_clean(app)
        session_id = app.session_state["active_id"]
        saved = self.db.get_session(user["id"], session_id)
        self.assertEqual(saved["summary"], "")
        self.assertIn("release is Friday", saved["transcript"])
        self.assertTrue(any("transcript is saved" in item.value for item in app.warning))
        self.button(app, "Retry summary").click().run()
        self.assert_clean(app)
        self.assertIn("Recovered summary", self.db.get_session(user["id"], session_id)["summary"])
        self.assertEqual(self.rag.index_transcript.call_count, 2)
        self.rag.index_transcript.assert_called_with(user["id"], session_id, saved["transcript"])

    def test_chat_success_persists_exchange_and_failure_keeps_history_unchanged(self) -> None:
        user = register_user(self.db, "Alice", "correct password")
        session = self.db.create_session(user["id"], "Planning", "Upload Media", "The release is Friday.", "- Release Friday.")
        app = self.app()
        self.login(app, "Alice")
        app.button(key="history_" + session["id"]).click().run()
        app.chat_input(key="question_" + session["id"]).set_value("When is the release?").run()
        self.assert_clean(app)
        history = self.db.get_messages(user["id"], session["id"])
        self.assertEqual(len(history), 2)
        self.assertEqual(history[1]["sources"][0]["text"], "The release is Friday.")
        self.rag.answer.side_effect = RAGError("Gemini timed out. Please try again.")
        app.chat_input(key="question_" + session["id"]).set_value("Who owns it?").run()
        self.assert_clean(app)
        self.assertEqual(len(self.db.get_messages(user["id"], session["id"])), 2)
        self.assertTrue(any("timed out" in item.value for item in app.error))
        self.assertEqual(app.session_state['chat_error_' + session['id']]['question'], 'Who owns it?')
        self.rag.answer.side_effect = None
        app.button(key='chat_retry_' + session['id']).click().run()
        self.assert_clean(app)
        self.assertEqual(len(self.db.get_messages(user['id'], session['id'])), 4)
        self.assertEqual(self.rag.answer.call_args.args[2], 'Who owns it?')
        app.button(key='toggle_chat_focus').click().run()
        self.assert_clean(app)
        self.assertTrue(app.session_state['chat_focus'])
        self.assertEqual(len(app.chat_message), 4)
        self.assertNotIn('Full Transcript', [tab.label for tab in app.tabs])
        app.button(key='toggle_chat_focus').click().run()
        self.assertIn('Full Transcript', [tab.label for tab in app.tabs])

    def test_media_requires_consent_and_changed_source_resets_it(self) -> None:
        user = register_user(self.db, 'Alice', 'correct password')
        app = self.app()
        self.login(app, 'Alice')
        self.assertTrue(app.button(key='process_youtube').disabled)
        app.text_input(key='url_youtube').input('https://youtu.be/dQw4w9WgXcQ').run()
        self.assertTrue(app.button(key='process_youtube').disabled)
        app.checkbox(key='consent_youtube').check().run()
        self.assertFalse(app.button(key='process_youtube').disabled)
        app.text_input(key='url_youtube').input('https://youtu.be/abcdefghijk').run()
        self.assertFalse(app.checkbox(key='consent_youtube').value)
        self.assertTrue(app.button(key='process_youtube').disabled)
        self.rag.index_transcript.assert_not_called()
        self.assertEqual(self.db.list_sessions(user['id']), [])


if __name__ == "__main__":
    unittest.main()
