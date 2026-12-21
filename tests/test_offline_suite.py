"""
Comprehensive offline unit and integration test suite for ZeroKey.
Uses stdlib unittest + mocked Playwright pages + FastAPI TestClient.
No browser or network access required.
"""

import asyncio
import base64
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from fastapi.testclient import TestClient

from config.settings import settings
from core import prompt_compiler
from core.file_uploader import FileUploader, sanitize_mime_extension
from providers import get_provider
from providers.chatgpt import extractor, toggles
from providers.chatgpt.extractor import (
    ChatGPTRateLimitError,
    ChatGPTUIError,
    classify_error_text,
)
from server.app import create_app
from server import routes as server_routes
from server.schemas import OpenAICompletionRequest, OpenAICompletionResponse, OpenAIMessage


# ---------------------------------------------------------------------------
# Lightweight Mock Playwright Helpers
# ---------------------------------------------------------------------------

class FakeElement:
    def __init__(
        self,
        visible: bool = False,
        text: str = "",
        html: str = "",
        attrs: dict = None,
        inside_assistant: bool = False,
        sub_locators: dict = None,
    ):
        self.visible = visible
        self.text = text
        self.html = html
        self.attrs = attrs or {}
        self.inside_assistant = inside_assistant
        self.sub_locators = sub_locators or {}
        self.clicked = 0

    async def is_visible(self, timeout=None):
        return self.visible

    async def is_enabled(self, timeout=None):
        return self.visible

    async def inner_text(self):
        return self.text

    async def inner_html(self):
        return self.html

    async def get_attribute(self, name):
        return self.attrs.get(name)

    async def click(self, timeout=None):
        self.clicked += 1
        # Simulate toggling aria-pressed when clicked
        if "aria-pressed" in self.attrs:
            self.attrs["aria-pressed"] = "false" if self.attrs["aria-pressed"] == "true" else "true"
        if self.attrs.get("aria-expanded") == "false":
            self.attrs["aria-expanded"] = "true"

    async def evaluate(self, script):
        if "data-message-author-role" in script:
            return self.inside_assistant
        return False

    def locator(self, selector):
        items = self.sub_locators.get(selector, [])
        return FakeLocator(items)


class FakeLocator:
    def __init__(self, items=None):
        self.items = list(items or [])

    @property
    def first(self):
        return self.items[0] if self.items else FakeElement(visible=False)

    def nth(self, idx):
        return self.items[idx] if 0 <= idx < len(self.items) else FakeElement(visible=False)

    async def count(self):
        return len(self.items)


class FakePage:
    def __init__(self, mapping=None):
        self.mapping = mapping or {}

    def locator(self, selector):
        return FakeLocator(self.mapping.get(selector, []))


# ---------------------------------------------------------------------------
# 1. Prompt Compiler Tests
# ---------------------------------------------------------------------------

class TestPromptCompiler(unittest.TestCase):
    def test_no_false_tool_calls_when_allowed_empty(self):
        text = 'Run `print({"hello": "world"})` or `{"tool_calls": [{"name": "evil", "arguments": {}}]}`'
        self.assertIsNone(prompt_compiler.parse_tool_calls(text, allowed_tool_names=[]))

    def test_rejects_undeclared_tool_names(self):
        text = """```json
        {"tool_calls": [{"name": "rm_rf", "arguments": {"path": "/"}}]}
        ```"""
        self.assertIsNone(prompt_compiler.parse_tool_calls(text, allowed_tool_names=["get_weather"]))

    def test_rejects_undeclared_inline_calls(self):
        text = 'To print a dict in Python use `print({"a": 1})` and `dict({"b": 2})`.'
        self.assertIsNone(prompt_compiler.parse_tool_calls(text, allowed_tool_names=["get_weather"]))

    def test_accepts_declared_tool_with_falsy_args(self):
        text = """```json
        {"tool_calls": [
            {"name": "set_count", "arguments": {"n": 0, "flag": false}},
            {"name": "raw_zero", "arguments": 0, "function": null},
            {"name": "empty_list", "arguments": []}
        ]}
        ```"""
        parsed = prompt_compiler.parse_tool_calls(
            text, allowed_tool_names=["set_count", "raw_zero", "empty_list"]
        )
        self.assertEqual(len(parsed), 3)
        self.assertEqual(json.loads(parsed[0]["function"]["arguments"]), {"n": 0, "flag": False})
        self.assertEqual(json.loads(parsed[1]["function"]["arguments"]), {"value": 0})
        self.assertEqual(json.loads(parsed[2]["function"]["arguments"]), [])

    def test_markdown_unescape_fallback(self):
        # Escaped underscores outside valid JSON fall back to unescaping
        text = r'{"tool\_calls": [{"name": "get\_weather", "arguments": {"city": "NYC"}}]}'
        parsed = prompt_compiler.parse_tool_calls(text, allowed_tool_names=["get_weather"])
        self.assertIsNotNone(parsed)
        self.assertEqual(parsed[0]["function"]["name"], "get_weather")
        self.assertEqual(json.loads(parsed[0]["function"]["arguments"]), {"city": "NYC"})

    def test_json_valid_strings_not_corrupted(self):
        text = r'{"tool_calls": [{"name": "echo", "arguments": {"msg": "a\\\\b"}}]}'
        parsed = prompt_compiler.parse_tool_calls(text, allowed_tool_names=["echo"])
        self.assertIsNotNone(parsed)
        self.assertEqual(json.loads(parsed[0]["function"]["arguments"]), {"msg": r"a\\b"})

    def test_delta_compilation_avoids_duplication(self):
        tools = [{"type": "function", "function": {"name": "search", "parameters": {}}}]
        messages = [
            {"role": "system", "content": "SECRET_SYSTEM_PROMPT"},
            {"role": "user", "content": "Find flights"},
            {"role": "assistant", "content": None, "tool_calls": [{"id": "c1", "function": {"name": "search"}}]},
            {"role": "tool", "tool_call_id": "c1", "content": '{"result": "ok"}'},
        ]
        delta_prompt, _ = prompt_compiler.compile_messages(messages, tools=tools, delta_only=True)
        self.assertNotIn("SECRET_SYSTEM_PROMPT", delta_prompt)
        self.assertNotIn("[EXTERNAL TOOL CALLING PROTOCOL]", delta_prompt)
        self.assertIn("[NEW TOOL RESULTS]", delta_prompt)
        self.assertIn('{"result": "ok"}', delta_prompt)

    def test_tool_choice_none_omits_tool_block(self):
        tools = [{"type": "function", "function": {"name": "search", "parameters": {}}}]
        messages = [{"role": "user", "content": "Hello"}]
        prompt, _ = prompt_compiler.compile_messages(messages, tools=tools, tool_choice="none")
        self.assertNotIn("[EXTERNAL TOOL CALLING PROTOCOL]", prompt)

    def test_tool_choice_specific_function_included(self):
        tools = [{"type": "function", "function": {"name": "search", "parameters": {}}}]
        messages = [{"role": "user", "content": "Hello"}]
        prompt, _ = prompt_compiler.compile_messages(
            messages,
            tools=tools,
            tool_choice={"type": "function", "function": {"name": "search"}},
        )
        self.assertIn('MUST invoke the specific tool "search"', prompt)

    def test_should_retry_tool_call(self):
        self.assertTrue(prompt_compiler.should_retry_tool_call("Sure, hello!", "required"))
        self.assertTrue(
            prompt_compiler.should_retry_tool_call(
                "Sure!", {"type": "function", "function": {"name": "search"}}
            )
        )
        self.assertTrue(
            prompt_compiler.should_retry_tool_call(
                "I can't execute local functions in this session.", "auto"
            )
        )
        self.assertFalse(
            prompt_compiler.should_retry_tool_call("The weather in Tokyo is sunny.", "auto")
        )
        retry_prompt = prompt_compiler.build_tool_call_retry_prompt(["search_flights"])
        self.assertIn("search_flights", retry_prompt)
        self.assertIn("tool_calls", retry_prompt)


# ---------------------------------------------------------------------------
# 2. File Uploader Security Tests
# ---------------------------------------------------------------------------

class TestFileUploader(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.allowed_dir = Path(self.tmp.name) / "allowed"
        self.allowed_dir.mkdir()
        self.secret_file = Path(self.tmp.name) / "secret.env"
        self.secret_file.write_text("SECRET=123", encoding="utf-8")
        self.ok_file = self.allowed_dir / "note.txt"
        self.ok_file.write_text("hello", encoding="utf-8")

    def tearDown(self):
        self.tmp.cleanup()

    def test_blocks_arbitrary_local_path_by_default(self):
        uploader = FileUploader(temp_dir=str(self.allowed_dir), allow_local_paths=False)
        with self.assertRaises(PermissionError):
            uploader.prepare_file(str(self.secret_file))

    def test_blocks_path_outside_allowed_dirs(self):
        uploader = FileUploader(
            temp_dir=str(self.allowed_dir),
            allow_local_paths=True,
            allowed_dirs=[str(self.allowed_dir)],
        )
        with self.assertRaises(PermissionError):
            uploader.prepare_file(str(self.secret_file))

    def test_allows_path_inside_allowed_dirs_when_opted_in(self):
        uploader = FileUploader(
            temp_dir=str(self.allowed_dir),
            allow_local_paths=True,
            allowed_dirs=[str(self.allowed_dir)],
        )
        path, is_temp = uploader.prepare_file(str(self.ok_file))
        self.assertEqual(Path(path), self.ok_file.resolve())
        self.assertFalse(is_temp)

    def test_rejects_remote_http_url(self):
        uploader = FileUploader(temp_dir=str(self.allowed_dir))
        with self.assertRaises(ValueError):
            uploader.prepare_file("https://example.com/image.png")

    def test_mime_sanitization_blocks_traversal(self):
        self.assertEqual(sanitize_mime_extension("image/jpeg"), "jpg")
        self.assertEqual(sanitize_mime_extension("image/png"), "png")
        with self.assertRaises(ValueError):
            sanitize_mime_extension("image/../../evil")

    def test_base64_decode_and_cleanup(self):
        uploader = FileUploader(temp_dir=str(self.allowed_dir))
        payload = base64.b64encode(b"fake-png-bytes").decode("ascii")
        path, is_temp = uploader.prepare_file(f"data:image/png;base64,{payload}")
        self.assertTrue(is_temp)
        self.assertTrue(os.path.exists(path))
        self.assertTrue(path.endswith(".png"))
        uploader.cleanup_temp_files([path])
        self.assertFalse(os.path.exists(path))


# ---------------------------------------------------------------------------
# 3. Extractor & Toggles Async Tests
# ---------------------------------------------------------------------------

class TestExtractorAndToggles(unittest.IsolatedAsyncioTestCase):
    async def test_error_inside_assistant_turn_ignored(self):
        fake_alert = FakeElement(
            visible=True,
            text="HTTP 429 means Too many requests; Something went wrong on the server.",
            inside_assistant=True,
        )
        page = FakePage({'div[role="alert"]': [fake_alert]})
        self.assertIsNone(await extractor.check_ui_error(page))

    async def test_real_rate_limit_banner_detected(self):
        fake_banner = FakeElement(
            visible=True,
            text="You've reached our limit for GPT-4o.",
            inside_assistant=False,
        )
        page = FakePage({'div[data-testid="error-message"]': [fake_banner]})
        err = await extractor.check_ui_error(page)
        self.assertIsNotNone(err)
        self.assertEqual(classify_error_text(err), "rate_limit")
        with self.assertRaises(ChatGPTRateLimitError):
            extractor.raise_for_ui_error(err)

    async def test_stale_response_raises_timeout(self):
        old_turn = FakeElement(
            visible=True,
            text="Old previous answer",
            sub_locators={".markdown, .prose, div.prose": [FakeElement(visible=False)]},
        )
        page = FakePage({'div[data-message-author-role="assistant"]': [old_turn]})
        with self.assertRaises(TimeoutError):
            await extractor.wait_for_completion(
                page,
                previous_count=1,
                timeout_seconds=1,
                previous_last_text="Old previous answer",
            )

    async def test_sources_deduped_and_label_skipped(self):
        label_btn = FakeElement(visible=True, text="Sources", attrs={})
        link1 = FakeElement(visible=True, text="Example", attrs={"href": "https://example.com"})
        link2 = FakeElement(visible=True, text="Example", attrs={"href": "https://example.com"})
        turn = FakeElement(
            visible=True,
            text="Answer body",
            sub_locators={
                'button:has-text("Sources")': [label_btn],
                'a[data-testid="web-search-citation"]': [link1, link2],
                ".markdown, .prose, div.prose": [FakeElement(visible=False)],
            },
        )
        page = FakePage({'div[data-message-author-role="assistant"]': [turn]})
        data = await extractor.extract_latest_response(page)
        self.assertEqual(data["sources"], ["[Example](https://example.com)"])

    def test_clean_markdown_html_strips_run_button_chrome(self):
        raw_html = (
            '<pre><div role="toolbar"><span>Python</span><button>Run</button>'
            '<span>Copy code</span></div>'
            '<code class="language-python">print({"a": 1})</code></pre>'
        )
        cleaned = extractor.clean_markdown_html(raw_html)
        self.assertIn('print({"a": 1})', cleaned)
        self.assertNotIn("Run", cleaned)
        self.assertNotIn("Copy code", cleaned)

    async def test_think_toggle_enables_and_disables(self):
        btn = FakeElement(visible=True, text="Think", attrs={"aria-pressed": "false"})
        page = FakePage({'button:has-text("Think")': [btn]})
        await toggles.set_think_mode(page, True)
        self.assertEqual(btn.attrs["aria-pressed"], "true")
        self.assertEqual(btn.clicked, 1)
        await toggles.set_think_mode(page, False)
        self.assertEqual(btn.attrs["aria-pressed"], "false")
        self.assertEqual(btn.clicked, 2)


# ---------------------------------------------------------------------------
# 4. Server Routes, Schemas, CORS, Auth & Provider Factory Tests
# ---------------------------------------------------------------------------

class TestServerAndProvider(unittest.TestCase):
    def setUp(self):
        self.app = create_app()
        self.client = TestClient(self.app)

    def test_unknown_provider_raises_value_error(self):
        with self.assertRaises(ValueError):
            get_provider("nonexistent_llm")

    def test_unique_openai_completion_ids(self):
        r1 = OpenAICompletionResponse(choices=[])
        r2 = OpenAICompletionResponse(choices=[])
        self.assertNotEqual(r1.id, r2.id)
        self.assertTrue(r1.id.startswith("chatcmpl-"))

    def test_root_service_name_is_zerokey(self):
        res = self.client.get("/")
        self.assertEqual(res.status_code, 200)
        self.assertIn("ZeroKey", res.json()["service"])

    def test_stream_true_returns_synthetic_sse(self):
        mock_result = {
            "prompt": "Hi",
            "response": "Hello stream!",
            "raw_content": "Hello stream!",
            "thought_process": None,
            "tool_calls": None,
            "sources": [],
            "toggles": {},
            "finish_reason": "stop",
            "status": "success",
        }
        with patch.object(server_routes.provider, "send_prompt", new=AsyncMock(return_value=mock_result)):
            res = self.client.post(
                "/v1/chat/completions",
                json={"model": "chatgpt", "stream": True, "messages": [{"role": "user", "content": "Hi"}]},
            )
            self.assertEqual(res.status_code, 200)
            self.assertTrue(res.headers.get("content-type", "").startswith("text/event-stream"))
            body = res.text
            self.assertIn("chat.completion.chunk", body)
            self.assertIn("Hello stream!", body)
            self.assertIn("data: [DONE]", body)

    def test_stream_true_emits_tool_calls_sse(self):
        mock_result = {
            "prompt": "Hi",
            "response": None,
            "raw_content": "",
            "thought_process": None,
            "tool_calls": [
                {"id": "call_abc", "type": "function", "function": {"name": "ping", "arguments": "{}"}}
            ],
            "sources": [],
            "toggles": {},
            "finish_reason": "tool_calls",
            "status": "success",
        }
        with patch.object(server_routes.provider, "send_prompt", new=AsyncMock(return_value=mock_result)):
            res = self.client.post(
                "/v1/chat/completions",
                json={"model": "chatgpt", "stream": True, "messages": [{"role": "user", "content": "Ping"}]},
            )
            self.assertEqual(res.status_code, 200)
            self.assertIn('"tool_calls"', res.text)
            self.assertIn('"index": 0', res.text)
            self.assertIn('"finish_reason": "tool_calls"', res.text)
            self.assertIn("data: [DONE]", res.text)

    def test_gemini_provider_registered_and_validates_conflicts(self):
        from providers.base_provider import BaseProvider
        from providers.gemini.provider import GeminiProvider

        gem = get_provider("gemini")
        self.assertIsInstance(gem, GeminiProvider)
        self.assertIsInstance(gem, BaseProvider)
        with self.assertRaises(ValueError):
            asyncio.run(gem.send_prompt("hi", web_search=True, deep_research=True))

    def test_conversation_modes_and_overrides(self):
        fp = prompt_compiler.compute_history_fingerprint
        turn1 = [{"role": "user", "content": "What is Docker?"}]
        turn1_fp = fp(turn1)
        turn2_match = turn1 + [
            {"role": "assistant", "content": "A container platform."},
            {"role": "user", "content": "Give an example."},
        ]
        turn2_diverge = [
            {"role": "user", "content": "Different topic"},
            {"role": "assistant", "content": "Sure."},
            {"role": "user", "content": "More please."},
        ]

        # auto: Turn 1 starts fresh; matching Turn 2 reuses with delta; diverged resets
        self.assertEqual(
            server_routes.resolve_conversation_strategy(turn1, None, None, mode="auto"),
            (True, False, "auto"),
        )
        self.assertEqual(
            server_routes.resolve_conversation_strategy(turn2_match, None, turn1_fp, mode="auto"),
            (False, True, "auto"),
        )
        self.assertEqual(
            server_routes.resolve_conversation_strategy(turn2_diverge, None, turn1_fp, mode="auto"),
            (True, False, "auto"),
        )

        # new_chat: always opens fresh with full context
        self.assertEqual(
            server_routes.resolve_conversation_strategy(turn2_match, None, turn1_fp, mode="new_chat"),
            (True, False, "new_chat"),
        )

        # reuse: always stays in current tab (delta when assistant history exists)
        self.assertEqual(
            server_routes.resolve_conversation_strategy(turn1, None, turn1_fp, mode="reuse"),
            (False, False, "reuse"),
        )
        self.assertEqual(
            server_routes.resolve_conversation_strategy(turn2_diverge, None, turn1_fp, mode="reuse"),
            (False, True, "reuse"),
        )

        # Explicit request.new_chat always overrides CONVERSATION_MODE
        self.assertEqual(
            server_routes.resolve_conversation_strategy(turn2_match, True, turn1_fp, mode="reuse"),
            (True, False, "reuse"),
        )
        self.assertEqual(
            server_routes.resolve_conversation_strategy(turn2_diverge, False, turn1_fp, mode="new_chat"),
            (False, True, "new_chat"),
        )

        # Invalid mode safely falls back to 'auto'
        self.assertEqual(
            server_routes.resolve_conversation_strategy(turn2_match, None, turn1_fp, mode="bogus"),
            (False, True, "auto"),
        )

    def test_v1_multiturn_auto_fingerprint_sequence(self):
        fake_resp = {
            "prompt": "",
            "response": "ok",
            "raw_content": "ok",
            "thought_process": None,
            "tool_calls": None,
            "sources": [],
            "toggles": {},
            "finish_reason": "stop",
            "status": "success",
        }
        send_mock = AsyncMock(return_value=fake_resp)
        old_fp = getattr(server_routes.provider, "last_conversation_fingerprint", None)
        try:
            server_routes.provider.last_conversation_fingerprint = None
            with patch.object(server_routes.provider, "send_prompt", new=send_mock), \
                 patch.object(settings, "CONVERSATION_MODE", "auto"):
                # Turn 1 -> new chat
                r1 = self.client.post(
                    "/v1/chat/completions",
                    json={"messages": [{"role": "user", "content": "Hello"}]},
                )
                self.assertEqual(r1.status_code, 200)
                self.assertTrue(send_mock.call_args.kwargs["new_chat"])

                # Turn 2 matching history -> same chat, delta only
                r2 = self.client.post(
                    "/v1/chat/completions",
                    json={
                        "messages": [
                            {"role": "user", "content": "Hello"},
                            {"role": "assistant", "content": "ok"},
                            {"role": "user", "content": "Follow up"},
                        ]
                    },
                )
                self.assertEqual(r2.status_code, 200)
                self.assertFalse(send_mock.call_args.kwargs["new_chat"])
                self.assertEqual(send_mock.call_args.kwargs["prompt"], "Follow up")

                # Turn 3 matching history -> still same chat, delta only
                r3 = self.client.post(
                    "/v1/chat/completions",
                    json={
                        "messages": [
                            {"role": "user", "content": "Hello"},
                            {"role": "assistant", "content": "ok"},
                            {"role": "user", "content": "Follow up"},
                            {"role": "assistant", "content": "ok"},
                            {"role": "user", "content": "Third question"},
                        ]
                    },
                )
                self.assertEqual(r3.status_code, 200)
                self.assertFalse(send_mock.call_args.kwargs["new_chat"])
                self.assertEqual(send_mock.call_args.kwargs["prompt"], "Third question")
        finally:
            server_routes.provider.last_conversation_fingerprint = old_fp

    def test_conflicting_search_and_deep_research_returns_400(self):
        res = self.client.post(
            "/v1/chat/completions",
            json={
                "model": "chatgpt",
                "web_search": True,
                "deep_research": True,
                "messages": [{"role": "user", "content": "Hi"}],
            },
        )
        self.assertEqual(res.status_code, 400)

    def test_timeout_error_maps_to_504_on_v1(self):
        with patch.object(server_routes.provider, "send_prompt", new=AsyncMock(side_effect=TimeoutError("stalled"))):
            res = self.client.post(
                "/v1/chat/completions",
                json={"model": "chatgpt", "messages": [{"role": "user", "content": "Hi"}]},
            )
            self.assertEqual(res.status_code, 504)

    def test_rate_limit_error_maps_to_429_and_unrelated_limit_is_500(self):
        with patch.object(
            server_routes.provider,
            "send_prompt",
            new=AsyncMock(side_effect=ChatGPTRateLimitError("You've reached our limit")),
        ):
            res = self.client.post(
                "/v1/chat/completions",
                json={"model": "chatgpt", "messages": [{"role": "user", "content": "Hi"}]},
            )
            self.assertEqual(res.status_code, 429)

        with patch.object(
            server_routes.provider,
            "send_prompt",
            new=AsyncMock(side_effect=RuntimeError("element limit reached in internal parser")),
        ):
            res = self.client.post(
                "/v1/chat/completions",
                json={"model": "chatgpt", "messages": [{"role": "user", "content": "Hi"}]},
            )
            self.assertEqual(res.status_code, 500)

    def test_cors_blocks_untrusted_origin(self):
        res = self.client.options(
            "/v1/chat/completions",
            headers={"Origin": "https://evil.example", "Access-Control-Request-Method": "POST"},
        )
        self.assertNotEqual(res.headers.get("access-control-allow-origin"), "*")
        self.assertNotEqual(res.headers.get("access-control-allow-origin"), "https://evil.example")

    def test_optional_bearer_auth(self):
        with patch.object(settings, "ZEROKEY_API_KEY", "test-secret-token"):
            res_unauth = self.client.get("/v1/models")
            self.assertEqual(res_unauth.status_code, 401)
            res_auth = self.client.get("/v1/models", headers={"Authorization": "Bearer test-secret-token"})
            self.assertEqual(res_auth.status_code, 200)

    def test_real_agent_cancel_restores_inventory(self):
        from tests import real_agent

        fl_before = next(f["available_seats"] for f in real_agent.FLIGHTS_CATALOG if f["flight_id"] == "FL-101")
        booked_fl = real_agent.book_flight("FL-101", "Test User")
        ref_fl = booked_fl["reservation"]["booking_reference"]
        real_agent.cancel_booking(ref_fl)
        fl_after = next(f["available_seats"] for f in real_agent.FLIGHTS_CATALOG if f["flight_id"] == "FL-101")
        self.assertEqual(fl_before, fl_after)

        ht_before = next(h["available_rooms"] for h in real_agent.HOTELS_CATALOG if h["hotel_id"] == "HT-10")
        booked_ht = real_agent.book_hotel("HT-10", "Test Guest", nights=2)
        ref_ht = booked_ht["reservation"]["booking_reference"]
        real_agent.cancel_booking(ref_ht)
        ht_after = next(h["available_rooms"] for h in real_agent.HOTELS_CATALOG if h["hotel_id"] == "HT-10")
        self.assertEqual(ht_before, ht_after)


if __name__ == "__main__":
    unittest.main()
