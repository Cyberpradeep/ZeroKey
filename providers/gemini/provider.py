"""
Experimental Gemini Web Provider Implementation.
Fulfills the BaseProvider contract using gemini.google.com via Playwright.
Reuses BrowserManager, FileUploader, prompt_compiler, and HTML cleanup helpers.

NOTE: Experimental — offline unit-tested against mocked pages. Live selector
behavior on gemini.google.com may require adjustments as Google updates its UI.
"""

import time
import asyncio
from typing import Dict, Any, List, Optional
from config.logger import get_logger
from core.browser_manager import BrowserManager
from core.file_uploader import FileUploader
from core import prompt_compiler
from providers.base_provider import BaseProvider
from providers.chatgpt.extractor import clean_markdown_html
from . import selectors as gemini_selectors

logger = get_logger("gemini_provider")


class GeminiProvider(BaseProvider):
    def __init__(self, browser_manager: Optional[BrowserManager] = None):
        self.browser_mgr = browser_manager or BrowserManager(
            start_url=gemini_selectors.GEMINI_URL,
            host_substring=gemini_selectors.GEMINI_HOST,
            prompt_selectors=gemini_selectors.PROMPT_INPUT,
        )
        self.file_uploader = FileUploader()
        self.last_conversation_fingerprint: Optional[str] = None

    async def initialize(self) -> None:
        await self.browser_mgr.initialize()

    async def is_ready(self) -> Dict[str, Any]:
        return await self.browser_mgr.get_status()

    async def new_chat(self) -> None:
        async with self.browser_mgr.lock:
            page = await self.browser_mgr.initialize()
            logger.info("Starting a new Gemini conversation session...")
            await page.goto(gemini_selectors.GEMINI_URL, wait_until="domcontentloaded", timeout=45000)
            await asyncio.sleep(1.5)
            self.last_conversation_fingerprint = None

    async def _get_turn_count(self, page) -> int:
        for sel in gemini_selectors.ASSISTANT_TURNS:
            try:
                count = await page.locator(sel).count()
                if count > 0:
                    return count
            except Exception:
                continue
        return 0

    async def _is_generating(self, page) -> bool:
        for sel in gemini_selectors.STOP_BUTTON:
            try:
                if await page.locator(sel).first.is_visible(timeout=200):
                    return True
            except Exception:
                continue
        return False

    async def _extract_latest_text(self, page) -> str:
        for sel in gemini_selectors.ASSISTANT_TURNS:
            try:
                turns = page.locator(sel)
                count = await turns.count()
                if count == 0:
                    continue
                last_turn = turns.nth(count - 1)
                for md_sel in gemini_selectors.MARKDOWN_CONTAINERS:
                    cand = last_turn.locator(md_sel).first
                    try:
                        if await cand.is_visible(timeout=250):
                            return clean_markdown_html(await cand.inner_html())
                    except Exception:
                        continue
                text = (await last_turn.inner_text()).strip()
                if text:
                    return text
            except Exception:
                continue
        return ""

    async def _wait_for_completion(
        self,
        page,
        previous_count: int,
        timeout_seconds: int,
        previous_last_text: str = "",
    ) -> str:
        start_time = time.monotonic()
        phase1_limit = min(20.0, float(timeout_seconds))
        started = False

        while (time.monotonic() - start_time) < phase1_limit:
            if await self._is_generating(page):
                started = True
                break
            if await self._get_turn_count(page) > previous_count:
                started = True
                break
            if previous_count > 0:
                curr = await self._extract_latest_text(page)
                if curr and curr != previous_last_text:
                    started = True
                    break
            await asyncio.sleep(0.3)

        if not started:
            raise TimeoutError(
                "Gemini generation did not start before timeout (no new turn or content change detected)."
            )

        last_text = ""
        stable_count = 0
        while (time.monotonic() - start_time) < timeout_seconds:
            generating = await self._is_generating(page)
            curr_text = await self._extract_latest_text(page)
            if not generating and curr_text:
                if previous_count > 0 and curr_text == previous_last_text and (await self._get_turn_count(page)) <= previous_count:
                    stable_count = 0
                elif curr_text == last_text:
                    stable_count += 1
                    if stable_count >= 2:
                        return curr_text
                else:
                    stable_count = 0
            last_text = curr_text
            await asyncio.sleep(0.5)

        raise TimeoutError(f"Gemini response did not complete within {timeout_seconds} seconds.")

    async def send_prompt(
        self,
        prompt: str,
        system_prompt: Optional[str] = None,
        tools: Optional[List[Dict[str, Any]]] = None,
        tool_choice: Any = None,
        think: bool = False,
        web_search: bool = False,
        deep_research: bool = False,
        files: Optional[List[str]] = None,
        new_chat: bool = False,
        timeout_seconds: int = 180,
        already_compiled: bool = False,
        allowed_tool_names: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        if web_search and deep_research:
            raise ValueError("Cannot enable both 'web_search' and 'deep_research' simultaneously.")

        async with self.browser_mgr.lock:
            page = await self.browser_mgr.initialize()

            effective_allowed_tools: Optional[List[str]] = allowed_tool_names
            if effective_allowed_tools is None and tools and not prompt_compiler.is_tool_calling_disabled(tool_choice):
                effective_allowed_tools = prompt_compiler.get_declared_tool_names(tools)
            if prompt_compiler.is_tool_calling_disabled(tool_choice):
                effective_allowed_tools = None

            final_prompt_text = prompt
            if not already_compiled and (system_prompt or tools):
                final_prompt_text, _ = prompt_compiler.compile_messages(
                    messages=[{"role": "user", "content": prompt}],
                    system_prompt=system_prompt,
                    tools=tools,
                    tool_choice=tool_choice,
                )

            if new_chat:
                await page.goto(gemini_selectors.GEMINI_URL, wait_until="domcontentloaded", timeout=45000)
                await asyncio.sleep(1.5)
                self.last_conversation_fingerprint = None

            temp_paths: List[str] = []
            try:
                if files:
                    temp_paths = await self.file_uploader.attach_files(page, files)

                prompt_locator = None
                for sel in gemini_selectors.PROMPT_INPUT:
                    loc = page.locator(sel).first
                    try:
                        if await loc.is_visible(timeout=2000):
                            prompt_locator = loc
                            break
                    except Exception:
                        continue

                if not prompt_locator:
                    raise RuntimeError("Could not find prompt input on gemini.google.com. Ensure you are logged in.")

                initial_count = await self._get_turn_count(page)
                previous_last_text = await self._extract_latest_text(page) if initial_count > 0 else ""

                await prompt_locator.click()
                await asyncio.sleep(0.2)
                try:
                    await prompt_locator.fill(final_prompt_text)
                except Exception:
                    await page.keyboard.insert_text(final_prompt_text)
                await asyncio.sleep(0.4)

                sent = False
                for sel in gemini_selectors.SEND_BUTTON:
                    btn = page.locator(sel).first
                    try:
                        if await btn.is_visible(timeout=1000) and await btn.is_enabled(timeout=1000):
                            await btn.click()
                            sent = True
                            break
                    except Exception:
                        continue
                if not sent:
                    await prompt_locator.press("Enter")

                content = await self._wait_for_completion(
                    page, initial_count, timeout_seconds, previous_last_text=previous_last_text
                )

                tool_calls = None
                if effective_allowed_tools:
                    tool_calls = prompt_compiler.parse_tool_calls(
                        content, allowed_tool_names=effective_allowed_tools
                    )
                    if not tool_calls and prompt_compiler.should_retry_tool_call(content, tool_choice):
                        retry_prompt = prompt_compiler.build_tool_call_retry_prompt(
                            effective_allowed_tools, tool_choice
                        )
                        retry_prev_count = await self._get_turn_count(page)
                        await prompt_locator.click()
                        try:
                            await prompt_locator.fill(retry_prompt)
                        except Exception:
                            await page.keyboard.insert_text(retry_prompt)
                        await prompt_locator.press("Enter")
                        retry_content = await self._wait_for_completion(
                            page, retry_prev_count, timeout_seconds, previous_last_text=content
                        )
                        retry_calls = prompt_compiler.parse_tool_calls(
                            retry_content, allowed_tool_names=effective_allowed_tools
                        )
                        content = retry_content
                        if retry_calls:
                            tool_calls = retry_calls

                finish_reason = "tool_calls" if tool_calls else "stop"
                return {
                    "prompt": prompt,
                    "response": None if tool_calls else content,
                    "raw_content": content,
                    "thought_process": None,
                    "tool_calls": tool_calls,
                    "sources": [],
                    "toggles": {
                        "think": bool(think),
                        "web_search": bool(web_search),
                        "deep_research": bool(deep_research),
                        "files_count": len(files) if files else 0,
                    },
                    "finish_reason": finish_reason,
                    "status": "success",
                }
            finally:
                if temp_paths:
                    self.file_uploader.cleanup_temp_files(temp_paths)

    async def close(self) -> None:
        await self.browser_mgr.close()
