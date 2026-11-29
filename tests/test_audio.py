"""Media unit tests: no network, model weights or system FFmpeg required."""
import io
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from modules import audio_processor as media


class Upload(io.BytesIO):
    name = "lecture.mp3"
    size = 0


class AudioTests(unittest.TestCase):
    def test_video_url_canonicalization(self):
        expected = "https://www.youtube.com/watch?v=dQw4w9WgXcQ"
        for url in (expected, "https://youtu.be/dQw4w9WgXcQ?t=4", "https://m.youtube.com/shorts/dQw4w9WgXcQ"):
            self.assertEqual(media.validate_youtube_url(url), expected)

    def test_rejects_non_video_and_untrusted_urls(self):
        for url in (
            "http://youtu.be/dQw4w9WgXcQ", "https://youtube.com.evil.test/watch?v=dQw4w9WgXcQ",
            "https://user:pass@youtube.com/watch?v=dQw4w9WgXcQ", "https://youtu.be:443/dQw4w9WgXcQ",
            "https://127.0.0.1/watch?v=dQw4w9WgXcQ", "https://youtube.com/playlist?list=123",
            "https://youtube.com/watch?v=dQw4w9WgXcQ&list=123", "https://youtu.be/short",
            "https://youtube.com/watch?v=dQw4w9WgXcQ&v=dQw4w9WgXcQ", "file:///etc/passwd",
        ):
            with self.subTest(url=url), self.assertRaises(media.MediaError):
                media.validate_youtube_url(url)

    def test_workspace_is_cleaned_after_error(self):
        with tempfile.TemporaryDirectory(dir=Path.cwd()) as base:
            with self.assertRaises(RuntimeError):
                with media.processing_workspace(Path(base)) as work:
                    (work / "private.wav").write_bytes(b"audio")
                    raise RuntimeError("failure")
            self.assertEqual(list(Path(base).iterdir()), [])

    def test_upload_size_is_measured_not_trusted(self):
        with tempfile.TemporaryDirectory(dir=Path.cwd()) as base, patch.object(media, "MAX_MEDIA_BYTES", 5):
            with self.assertRaises(media.MediaError):
                media.save_upload(Upload(b"123456"), Path(base))
            self.assertEqual(list(Path(base).iterdir()), [])

    def test_upload_validates_empty_and_extension(self):
        with tempfile.TemporaryDirectory(dir=Path.cwd()) as base:
            with self.assertRaises(media.MediaError):
                media.save_upload(Upload(b""), Path(base))
            upload = Upload(b"hello")
            upload.name = "bad.exe"
            with self.assertRaises(media.MediaError):
                media.save_upload(upload, Path(base))
            upload.name = "../../lecture.mp3"
            result = media.save_upload(upload, Path(base))
            self.assertEqual(result, Path(base) / "upload.mp3")
            self.assertEqual(result.read_bytes(), b"hello")

    def test_microphone_uses_wav(self):
        with tempfile.TemporaryDirectory(dir=Path.cwd()) as base:
            result = media.save_upload(Upload(b"wav"), Path(base), microphone=True)
            self.assertEqual(result.name, "microphone.wav")

    def test_duration_size_and_live_checks_run_before_download(self):
        self.assertEqual(media._validate_video_info({"duration": 50}), 50)
        for info in ({"duration": 50, "is_live": True}, {"duration": 10801}, {"duration": float("nan")},
                     {"duration": 50, "filesize": media.MAX_MEDIA_BYTES + 1}, {"duration": 0},
                     {"_type": "playlist", "duration": 50}):
            with self.subTest(info=info), self.assertRaises(media.MediaError):
                media._validate_video_info(info)

    def test_non_speech_is_not_indexed(self):
        class Model:
            def transcribe(self, *args, **kwargs):
                return {"text": "Invented words", "segments": [{"text": "Invented words", "no_speech_prob": 0.99}]}
        with tempfile.TemporaryDirectory(dir=Path.cwd()) as base:
            path = Path(base) / "test.mp3"
            path.write_bytes(b"audio")
            with patch.object(media, "_require_ffmpeg"), patch.object(media, "_media_duration", return_value=1), patch.object(media, "_load_whisper", return_value=Model()):
                with self.assertRaises(media.MediaError):
                    media.transcribe_audio(path, Path(base))

    def test_english_scope_rejects_other_languages(self):
        from unittest.mock import Mock
        model = Mock()
        with tempfile.TemporaryDirectory(dir=Path.cwd()) as base:
            path = Path(base) / 'lecture.mp3'
            path.write_bytes(b'audio')
            with patch.object(media, '_require_ffmpeg'), patch.object(media, '_media_duration', return_value=12), patch.object(media, '_load_whisper', return_value=model):
                model.transcribe.return_value = {'text': 'An English lecture.', 'language': 'en'}
                self.assertEqual(media.transcribe_audio(path, Path(base))['text'], 'An English lecture.')
                model.transcribe.return_value = {'text': 'Bonjour tout le monde.', 'language': 'fr'}
                with self.assertRaisesRegex(media.MediaError, 'English recordings only'):
                    media.transcribe_audio(path, Path(base))


if __name__ == "__main__":
    unittest.main()
