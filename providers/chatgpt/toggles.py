"""
ChatGPT Feature Toggles Controller.
Controls the inline Think button and the '+' menu items (Web search, Deep research),
supporting both enabling and best-effort deactivation.
"""

import asyncio
from typing import List
from playwright.async_api import Page
from config import selectors
from config.logger import get_logger

logger = get_logger("chatgpt_toggles")


async def _is_toggle_active(button) -> bool:
    """Checks semantic ARIA/data state attributes to determine if a toggle is active."""
    aria_pressed = await button.get_attribute("aria-pressed")
    if aria_pressed is not None:
        return aria_pressed.lower() == "true"
    data_state = (await button.get_attribute("data-state") or "").lower()
    if data_state in ("active", "checked", "on", "selected"):
        return True
    aria_checked = await button.get_attribute("aria-checked")
    if aria_checked is not None:
        return aria_checked.lower() == "true"
    return False


async def _deactivate_chip(page: Page, label_selectors: List[str], name: str) -> None:
    """Best-effort removal of an active composer pill/chip for Web search or Deep research."""
    for sel in label_selectors:
        try:
            chip = page.locator(sel).first
            if await chip.is_visible(timeout=400):
                logger.info(f"Deactivating {name}...")
                await chip.click()
                await asyncio.sleep(0.3)
                return
        except Exception:
            continue


async def set_think_mode(page: Page, enable: bool):
    """
    Reconciles the Think button on the prompt bar to match `enable`.
    """
    try:
        think_btn = None
        for sel in selectors.THINK_BUTTON:
            btn = page.locator(sel).first
            if await btn.is_visible(timeout=1000):
                think_btn = btn
                break

        if not think_btn:
            logger.info("Think button not found on prompt bar, skipping.")
            return

        is_active = await _is_toggle_active(think_btn)

        if enable and not is_active:
            logger.info("Activating Think mode...")
            await think_btn.click()
            await asyncio.sleep(0.4)
        elif not enable and is_active:
            logger.info("Deactivating Think mode...")
            await think_btn.click()
            await asyncio.sleep(0.4)
    except Exception as e:
        logger.warning(f"Error adjusting Think toggle: {e}")


async def open_plus_menu(page: Page) -> bool:
    """Clicks the '+' button to reveal the tools menu."""
    for sel in selectors.PLUS_BUTTON:
        btn = page.locator(sel).first
        try:
            if await btn.is_visible(timeout=800):
                await btn.click()
                await asyncio.sleep(0.5)
                return True
        except Exception:
            continue
    return False


async def set_web_search(page: Page, enable: bool):
    """Enables or deactivates Web search."""
    if not enable:
        await _deactivate_chip(
            page,
            [
                'button[aria-label*="Web search"][aria-pressed="true"]',
                'button[aria-label*="Remove Web search"]',
                'button[aria-label*="Search"][aria-pressed="true"]',
                'form button:has-text("Search"):has(svg)',
            ],
            "Web search",
        )
        return
    logger.info("Enabling Web search via '+' menu...")
    if await open_plus_menu(page):
        for sel in selectors.WEB_SEARCH_ITEM:
            item = page.locator(sel).first
            try:
                if await item.is_visible(timeout=1500):
                    await item.click()
                    await asyncio.sleep(0.5)
                    logger.info("Web search enabled.")
                    return
            except Exception:
                continue
        logger.warning("Could not find Web search menu item.")


async def set_deep_research(page: Page, enable: bool):
    """Enables or deactivates Deep research."""
    if not enable:
        await _deactivate_chip(
            page,
            [
                'button[aria-label*="Deep research"][aria-pressed="true"]',
                'button[aria-label*="Remove Deep research"]',
                'form button:has-text("Deep research"):has(svg)',
            ],
            "Deep research",
        )
        return
    logger.info("Enabling Deep research via '+' menu...")
    if await open_plus_menu(page):
        for sel in selectors.DEEP_RESEARCH_ITEM:
            item = page.locator(sel).first
            try:
                if await item.is_visible(timeout=1500):
                    await item.click()
                    await asyncio.sleep(0.5)
                    logger.info("Deep research enabled.")
                    return
            except Exception:
                continue
        logger.warning("Could not find Deep research menu item.")
