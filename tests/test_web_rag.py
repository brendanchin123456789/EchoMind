import asyncio
import errno
import socket
import time
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

import httpx
from google.genai import errors
from modules.web_rag import WebRAGEngine
from modules.rag_engine import RAGError


class WebGeminiTests(unittest.TestCase):
    def test_primary_transport_failure_skips_cloud_tiers_for_ollama(self):
        engine = WebRAGEngine(Path("data"), "example", "primary", "a,b,c,d", "qwen2.5:3b")
        answer = ("Answer [1]", "ollama/qwen2.5:3b")

        async def local_chunks(*args):
            yield answer

        async def stream_answer():
            return [item async for item in engine.stream_text("question", time.monotonic() + 120)]

        for error in (
            httpx.TransportError("offline"), socket.gaierror("DNS lookup failed"),
            httpx.ConnectTimeout("connect timed out"), OSError(errno.ENETUNREACH, "offline"),
        ):
            for streaming in (True, False):
                with self.subTest(error=type(error), streaming=streaming), patch("google.genai.Client") as client, patch.object(
                    engine, "local_stream", side_effect=local_chunks
                ) as local:
                    if streaming:
                        models = client.return_value.aio.__aenter__.return_value.models
                        models.generate_content_stream = AsyncMock(side_effect=error)
                        self.assertEqual(asyncio.run(stream_answer()), [answer])
                        models.generate_content_stream.assert_awaited_once()
                    else:
                        call = client.return_value.__enter__.return_value.models.generate_content
                        call.side_effect = error
                        self.assertEqual(engine._generate("question", "instructions"), answer[0])
                        call.assert_called_once()
                    client.assert_called_once()
                    local.assert_called_once()

    def test_transient_primary_failure_falls_back_once(self):
        from modules.rag_engine import GeminiError
        engine = WebRAGEngine(Path("data"), "example", "primary", "fallback")
        for status in [429, 500, 502, 503, 504]:
            expected = ["primary", "primary", "fallback"] if status in (503, 504) else ["primary", "fallback"]
            failures = [GeminiError(status, "unavailable")] * (len(expected) - 1)
            with self.subTest(status=status), patch("modules.rag_engine.time.sleep"), patch.object(engine, "_generate_once",
                    side_effect=failures + [("Answer [1]", "fallback")]) as call:
                self.assertEqual(engine._generate("question", "instructions"), "Answer [1]")
                self.assertEqual([args.args[0] for args in call.call_args_list], expected)

    def test_local_fallback_requires_capacity_failure_on_every_model(self):
        from modules.rag_engine import GeminiError
        engine = WebRAGEngine(Path("data"), "example", "first", "second,third")
        for codes in [(429,503,429),(502,502,502),(404,503,429)]:
            with self.subTest(codes=codes), patch.object(engine, "_generate_once",
                    side_effect=[GeminiError(code,"provider error") for code in codes]), patch.object(engine, "local_stream") as local:
                async def chunks(*args):
                    yield "Friday [1]", "ollama/test"
                local.side_effect = chunks
                if codes[0] != 404:
                    self.assertEqual(engine._generate("question", "context"), "Friday [1]")
                else:
                    with self.assertRaises(GeminiError):
                        engine._generate("question", "context")
                    local.assert_not_called()

    def test_access_and_quota_errors_preserve_reason_without_key(self):
        engine = WebRAGEngine(Path("data"), "synthetic-key", "test-model")
        with patch("google.genai.Client") as client:
            call = client.return_value.__enter__.return_value.models.generate_content
            for code, reason in [(403, "Verification required")]:
                with self.subTest(code=code):
                    call.side_effect = errors.APIError(code, {"error": {"message": reason + " synthetic-key"}})
                    with self.assertRaisesRegex(RAGError, reason) as caught:
                        engine._generate("test", "test")
                    self.assertEqual(caught.exception.status, code)
                    self.assertNotIn("synthetic-key", str(caught.exception))

    def test_service_failure_is_bounded_and_safe(self):
        engine = WebRAGEngine(Path("data"), "synthetic-key", "test-model")
        with patch("google.genai.Client") as client:
            call = client.return_value.__enter__.return_value.models.generate_content
            call.side_effect = errors.APIError(
                503, {"error": {"message": "sensitive service detail"}}
            )
            with patch("modules.rag_engine.time.sleep"), self.assertRaisesRegex(RAGError, "temporarily busy"):
                engine._generate("test prompt", "test system")
            self.assertEqual(call.call_count, 2)
            self.assertEqual(
                client.call_args.kwargs["http_options"].retry_options.attempts, 1
            )
