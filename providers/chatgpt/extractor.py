"""
Response and metadata extractor for ChatGPT Web.
Captures generated markdown prose, collapsible thought processes, and web search citations.
"""

import time
import asyncio
from typing import Dict, Any, List, Optional
from bs4 import BeautifulSoup
from markdownify import markdownify as md
from playwright.async_api import Page
from config import selectors
from config.logger import get_logger

logger = get_logger("chatgpt_extractor")

CODE_CHROME_LABELS = {"copy", "copy code", "run", "run code", "edit", "wrap", "download"}


def clean_markdown_html(html: str) -> str:
    """
    Removes ChatGPT UI chrome (action buttons, copy/run toolbars) inside extracted
    assistant HTML before converting to Markdown, while preserving code content and language.
    """
    if not html:
        return ""
    soup = BeautifulSoup(html, "html.parser")

    # Remove interactive buttons and hidden UI icons
    for tag in soup.find_all(["button"]):
        tag.decompose()

    # Inside code blocks, strip header toolbars / standalone "Run" / "Copy" labels
    for pre in soup.find_all("pre"):
        code_el = pre.find("code")
        if code_el is None:
            continue
        for node in list(pre.find_all(["div", "span"])):
            if getattr(node, "attrs", None) is None:
                continue
            if node is code_el or code_el in node.parents or node in code_el.parents:
                continue
            txt = (node.get_text(" ", strip=True) or "").lower()
            if txt in CODE_CHROME_LABELS or node.get("role") == "toolbar":
                node.decompose()

    return md(str(soup), strip=["button"]).strip()


class ChatGPTUIError(RuntimeError):
    """Raised when ChatGPT displays an error banner during generation."""


class ChatGPTRateLimitError(ChatGPTUIError):
    """Raised when ChatGPT displays a rate-limit or capacity banner."""


def classify_error_text(text: str) -> Optional[str]:
    """Classifies banner text as 'rate_limit', 'ui_error', or None if benign."""
    if not text:
        return None
    lowered = text.strip().lower()
    if len(lowered) <= 4:
        return None
    for pat in getattr(selectors, "RATE_LIMIT_PATTERNS", []):
        if pat in lowered:
            return "rate_limit"
    for pat in getattr(selectors, "UI_ERROR_PATTERNS", []):
        if pat in lowered:
            return "ui_error"
    return None


def raise_for_ui_error(text: str) -> None:
    kind = classify_error_text(text)
    if kind == "rate_limit":
        raise ChatGPTRateLimitError(f"ChatGPT Rate Limit: {text}")
    raise ChatGPTUIError(f"ChatGPT Web Error: {text}")


async def get_assistant_turn_count(page: Page) -> int:
    """Counts how many assistant turns exist on the page."""
    for sel in selectors.ASSISTANT_TURNS:
        try:
            count = await page.locator(sel).count()
            if count > 0:
                return count
        except Exception:
            continue
    return 0


async def _is_inside_assistant_turn(elem) -> bool:
    """Returns True if the element is nested inside an assistant message turn."""
    try:
        return bool(
            await elem.evaluate(
                "el => !!el.closest('[data-message-author-role=\"assistant\"], [data-chatgpt-assistant-response], [data-final-response]')"
            )
        )
    except Exception:
        return False


async def check_ui_error(page: Page) -> Optional[str]:
    """
    Detects visible ChatGPT UI error or rate-limit banners strictly outside
    assistant message turns so model answers discussing errors never trigger aborts.
    """
    for sel in getattr(selectors, "ERROR_BANNERS", []):
        try:
            locator = page.locator(sel)
            count = await locator.count()
            if count == 0:
                continue
            for idx in range(min(count, 5)):
                elem = locator.nth(idx)
                if not await elem.is_visible(timeout=100):
                    continue
                if await _is_inside_assistant_turn(elem):
                    continue
                text = (await elem.inner_text()).strip()
                if classify_error_text(text) is not None:
                    return text
        except Exception:
            continue
    return None


async def _is_stop_button_visible(page: Page) -> bool:
    for stop_sel in selectors.STOP_BUTTON:
        try:
            if await page.locator(stop_sel).first.is_visible(timeout=200):
                return True
        except Exception:
            continue
    return False


async def wait_for_completion(
    page: Page,
    previous_count: int,
    timeout_seconds: int = 180,
    previous_last_text: str = "",
) -> Dict[str, Any]:
    """
    Watches generation lifecycle:
    1. Detects start via stop button appearance, turn count increment, or changed response text.
    2. Raises TimeoutError if generation never starts (preventing stale previous-turn returns).
    3. Waits for stop button detachment and text stabilization.
    4. Aborts immediately with typed exception if a UI error/rate-limit banner is displayed.
    """
    start_time = time.monotonic()
    phase1_limit = min(20.0, float(timeout_seconds))

    # Phase 1: Wait for generation to begin
    generation_started = False
    while (time.monotonic() - start_time) < phase1_limit:
        err = await check_ui_error(page)
        if err:
            logger.error("ChatGPT UI error banner detected", error=err)
            raise_for_ui_error(err)

        if await _is_stop_button_visible(page):
            generation_started = True
            break

        count = await get_assistant_turn_count(page)
        if count > previous_count:
            generation_started = True
            break

        if previous_count > 0:
            current_snapshot = await extract_latest_response(page)
            curr_text = current_snapshot.get("content", "")
            if curr_text and curr_text != previous_last_text:
                generation_started = True
                break

        await asyncio.sleep(0.3)

    if not generation_started:
        # Final check before failing to avoid returning stale content
        err = await check_ui_error(page)
        if err:
            raise_for_ui_error(err)
        count = await get_assistant_turn_count(page)
        snapshot = await extract_latest_response(page)
        curr_text = snapshot.get("content", "")
        if count > previous_count or (curr_text and curr_text != previous_last_text):
            generation_started = True
        else:
            logger.error(
                "Generation did not start within timeout window",
                previous_turns=previous_count,
                current_turns=count,
            )
            raise TimeoutError(
                "ChatGPT generation did not start before timeout (no new assistant turn or content change detected)."
            )

    logger.info("Generation activity check", started=generation_started, previous_turns=previous_count)

    # Phase 2: Wait for generation completion and text stabilization
    last_text = ""
    stable_count = 0

    while (time.monotonic() - start_time) < timeout_seconds:
        err = await check_ui_error(page)
        if err:
            logger.error("ChatGPT UI error banner detected during generation", error=err)
            raise_for_ui_error(err)

        is_generating = await _is_stop_button_visible(page)
        current_data = await extract_latest_response(page)
        current_text = current_data["content"]

        if not is_generating and len(current_text) > 0:
            if previous_count > 0 and current_text == previous_last_text and (await get_assistant_turn_count(page)) <= previous_count:
                # Still seeing the prior turn text; keep waiting briefly
                stable_count = 0
            elif current_text == last_text:
                stable_count += 1
                if stable_count >= 2:
                    logger.info("Generation confirmed complete", chars=len(current_text), stable_count=stable_count)
                    return current_data
            else:
                stable_count = 0

        last_text = current_text
        await asyncio.sleep(0.5)

    raise TimeoutError(
        f"Response generation did not complete within {timeout_seconds} seconds."
    )


async def extract_latest_response(page: Page) -> Dict[str, Any]:
    """
    Extracts the latest assistant answer, plus any thought process or deduplicated citations.
    """
    content = ""
    thought_process = None
    sources: List[str] = []
    seen_sources = set()

    for sel in selectors.ASSISTANT_TURNS:
        try:
            turns = page.locator(sel)
            count = await turns.count()
            if count == 0:
                continue

            last_turn = turns.nth(count - 1)

            # 1. Extract thought process (Think mode) if present
            for thought_sel in selectors.THOUGHT_CONTAINERS:
                try:
                    thought_elem = last_turn.locator(thought_sel).first
                    if not await thought_elem.is_visible(timeout=200):
                        continue
                    # Attempt to expand collapsed thought button/details gently
                    try:
                        expanded = await thought_elem.get_attribute("aria-expanded")
                        if expanded == "false":
                            await thought_elem.click(timeout=500)
                            await asyncio.sleep(0.2)
                    except Exception:
                        pass
                    thought_text = (await thought_elem.inner_text()).strip()
                    if thought_text:
                        thought_process = thought_text
                        break
                except Exception:
                    pass

            # 2. Extract sources / citations if present (skip standalone button chrome)
            for src_sel in selectors.SOURCE_CONTAINERS:
                try:
                    src_elems = last_turn.locator(src_sel)
                    src_count = await src_elems.count()
                    for i in range(src_count):
                        item = src_elems.nth(i)
                        href = await item.get_attribute("href")
                        text = (await item.inner_text()).strip()
                        if href:
                            entry = f"[{text}]({href})" if text else href
                        elif text and text.lower() not in ("sources", "citations"):
                            entry = text
                        else:
                            continue
                        if entry not in seen_sources:
                            seen_sources.add(entry)
                            sources.append(entry)
                except Exception:
                    pass

            # 3. Extract main content (Markdown prose)
            prose_elem = None
            for md_sel in selectors.MARKDOWN_CONTAINERS:
                cand = last_turn.locator(md_sel).first
                try:
                    if await cand.is_visible(timeout=300):
                        prose_elem = cand
                        break
                except Exception:
                    continue
            if prose_elem is None:
                # Backward compatibility with legacy mock selector lookup
                legacy = last_turn.locator(".markdown, .prose, div.prose").first
                try:
                    if await legacy.is_visible(timeout=200):
                        prose_elem = legacy
                except Exception:
                    pass
            if prose_elem is not None:
                html = await prose_elem.inner_html()
                content = clean_markdown_html(html)
            else:
                content = (await last_turn.inner_text()).strip()
                if content.startswith("ChatGPT said:"):
                    content = content[len("ChatGPT said:"):].strip()

            if content:
                break
        except Exception:
            continue

    return {
        "content": content,
        "thought_process": thought_process,
        "sources": sources,
    }
