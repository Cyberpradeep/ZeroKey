"""
ChatGPT Provider Implementation.
Coordinates browser lifecycle, feature toggles (Think, Web Search, Deep Research),
file attachments (with temp cleanup), and validated response extraction.
"""

import asyncio
from typing import Dict, Any, List, Optional
from config.logger import get_logger
from providers.base_provider import BaseProvider
from core.browser_manager import BrowserManager
from core.file_uploader import FileUploader
from core import prompt_compiler
from config import selectors
from . import toggles
from . import extractor

logger = get_logger("chatgpt_provider")


class ChatGPTProvider(BaseProvider):
    def __init__(self, browser_manager: Optional[BrowserManager] = None):
        self.browser_mgr = browser_manager or BrowserManager()
        self.file_uploader = FileUploader()
        self.last_conversation_fingerprint: Optional[str] = None

    async def initialize(self) -> None:
        """Initializes the persistent browser context and navigates to ChatGPT."""
        await self.browser_mgr.initialize()

    async def is_ready(self) -> Dict[str, Any]:
        """Returns browser and interface status."""
        return await self.browser_mgr.get_status()

    async def new_chat(self) -> None:
        """Navigates to a fresh chat window."""
        async with self.browser_mgr.lock:
            page = await self.browser_mgr.initialize()
            logger.info("Starting a new conversation session...")
            await page.goto("https://chatgpt.com/", wait_until="domcontentloaded", timeout=45000)
            await asyncio.sleep(1.5)
            await self.browser_mgr.dismiss_popups()
            self.last_conversation_fingerprint = None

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
        """
        Sends prompt with optional system instructions, tool definitions,
        selected toggles, and file attachments.
        """
        if web_search and deep_research:
            raise ValueError("Cannot enable both 'web_search' and 'deep_research' simultaneously.")

        async with self.browser_mgr.lock:
            page = await self.browser_mgr.initialize()

            # Resolve declared tool names for safe, validated parsing
            effective_allowed_tools: Optional[List[str]] = allowed_tool_names
            if effective_allowed_tools is None and tools and not prompt_compiler.is_tool_calling_disabled(tool_choice):
                effective_allowed_tools = prompt_compiler.get_declared_tool_names(tools)
            if prompt_compiler.is_tool_calling_disabled(tool_choice):
                effective_allowed_tools = None

            # Compile composite prompt if not already compiled by caller
            final_prompt_text = prompt
            if not already_compiled and (system_prompt or tools):
                compiled_text, _ = prompt_compiler.compile_messages(
                    messages=[{"role": "user", "content": prompt}],
                    system_prompt=system_prompt,
                    tools=tools,
                    tool_choice=tool_choice,
                )
                final_prompt_text = compiled_text

            if new_chat:
                logger.info("Resetting conversation before sending prompt...")
                await page.goto("https://chatgpt.com/", wait_until="domcontentloaded", timeout=45000)
                # Wait for hydrated prompt box instead of a fixed short sleep
                for _ in range(16):
                    found = False
                    for sel in selectors.PROMPT_INPUT:
                        try:
                            if await page.locator(sel).first.is_visible(timeout=250):
                                found = True
                                break
                        except Exception:
                            continue
                    if found:
                        break
                    await asyncio.sleep(0.5)
                self.last_conversation_fingerprint = None

            await self.browser_mgr.dismiss_popups()

            temp_paths: List[str] = []
            try:
                # 1. Reconcile feature toggles (both enabling and disabling)
                await toggles.set_think_mode(page, bool(think))
                await toggles.set_web_search(page, bool(web_search))
                await toggles.set_deep_research(page, bool(deep_research))

                # 2. Attach any files or images
                if files:
                    temp_paths = await self.file_uploader.attach_files(page, files)

                # 3. Locate prompt input box
                prompt_locator = None
                for sel in selectors.PROMPT_INPUT:
                    loc = page.locator(sel).first
                    try:
                        if await loc.is_visible(timeout=2000):
                            prompt_locator = loc
                            break
                    except Exception:
                        continue

                if not prompt_locator:
                    logger.warning("Prompt box not visible. Re-navigating to chatgpt.com...")
                    await page.goto("https://chatgpt.com/", wait_until="networkidle", timeout=45000)
                    await asyncio.sleep(2)
                    for sel in selectors.PROMPT_INPUT:
                        loc = page.locator(sel).first
                        try:
                            if await loc.is_visible(timeout=3000):
                                prompt_locator = loc
                                break
                        except Exception:
                            continue

                if not prompt_locator:
                    raise RuntimeError("Could not find prompt input on chatgpt.com. Ensure you are logged in.")

                # 4. Snapshot existing turns before sending (prevents stale response returns)
                initial_count = await extractor.get_assistant_turn_count(page)
                previous_last_text = ""
                if initial_count > 0:
                    prev_data = await extractor.extract_latest_response(page)
                    previous_last_text = prev_data.get("content", "")

                # 5. Type prompt
                logger.info("Typing prompt into composer...")
                await prompt_locator.click()
                await asyncio.sleep(0.2)

                try:
                    await prompt_locator.fill(final_prompt_text)
                except Exception:
                    await page.keyboard.press("Control+A")
                    await page.keyboard.press("Backspace")
                    await page.keyboard.insert_text(final_prompt_text)

                await asyncio.sleep(0.5)

                # 6. Click send
                sent = False
                for sel in selectors.SEND_BUTTON:
                    btn = page.locator(sel).first
                    try:
                        if await btn.is_visible(timeout=1000) and await btn.is_enabled(timeout=1000):
                            logger.info(f"Clicking send button: {sel}")
                            await btn.click()
                            sent = True
                            break
                    except Exception:
                        continue

                if not sent:
                    logger.info("Clicking fallback: pressing Enter...")
                    await prompt_locator.press("Enter")

                # 7. Wait for completion and extract response
                logger.info("Waiting for generation to finish...")
                extracted = await extractor.wait_for_completion(
                    page,
                    initial_count,
                    timeout_seconds,
                    previous_last_text=previous_last_text,
                )

                # Parse tool calls ONLY when tools were explicitly declared & enabled
                tool_calls = None
                if effective_allowed_tools:
                    tool_calls = prompt_compiler.parse_tool_calls(
                        extracted["content"],
                        allowed_tool_names=effective_allowed_tools,
                    )

                    # One-shot retry if required or model gave a tool-disconnection refusal
                    if not tool_calls and prompt_compiler.should_retry_tool_call(
                        extracted["content"], tool_choice
                    ):
                        logger.info(
                            "Retrying once for JSON tool_calls output",
                            allowed_tools=effective_allowed_tools,
                        )
                        retry_prompt = prompt_compiler.build_tool_call_retry_prompt(
                            effective_allowed_tools, tool_choice
                        )
                        retry_prev_count = await extractor.get_assistant_turn_count(page)
                        retry_prev_text = extracted.get("content", "")
                        await prompt_locator.click()
                        await asyncio.sleep(0.2)
                        try:
                            await prompt_locator.fill(retry_prompt)
                        except Exception:
                            await page.keyboard.press("Control+A")
                            await page.keyboard.press("Backspace")
                            await page.keyboard.insert_text(retry_prompt)
                        await asyncio.sleep(0.4)
                        retry_sent = False
                        for sel in selectors.SEND_BUTTON:
                            btn = page.locator(sel).first
                            try:
                                if await btn.is_visible(timeout=1000) and await btn.is_enabled(timeout=1000):
                                    await btn.click()
                                    retry_sent = True
                                    break
                            except Exception:
                                continue
                        if not retry_sent:
                            await prompt_locator.press("Enter")
                        retry_extracted = await extractor.wait_for_completion(
                            page,
                            retry_prev_count,
                            timeout_seconds,
                            previous_last_text=retry_prev_text,
                        )
                        retry_calls = prompt_compiler.parse_tool_calls(
                            retry_extracted["content"],
                            allowed_tool_names=effective_allowed_tools,
                        )
                        if retry_calls:
                            extracted = retry_extracted
                            tool_calls = retry_calls
                        else:
                            logger.warning("Tool-call retry still returned prose without valid tool_calls")
                            extracted = retry_extracted

                finish_reason = "tool_calls" if tool_calls else "stop"

                return {
                    "prompt": prompt,
                    "response": None if tool_calls else extracted["content"],
                    "raw_content": extracted["content"],
                    "thought_process": extracted.get("thought_process"),
                    "tool_calls": tool_calls,
                    "sources": extracted.get("sources", []),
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
        """Shuts down browser context."""
        await self.browser_mgr.close()
