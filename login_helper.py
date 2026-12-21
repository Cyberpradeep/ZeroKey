"""
One-time Login Helper for ZeroKey.
Launches a visible Chromium window with a persistent user profile directory.
Log into your ChatGPT account once, and the session will be saved for the API server.
"""

import os
from playwright.sync_api import sync_playwright
from config.settings import settings
from core.browser_manager import build_launch_kwargs

USER_DATA_DIR = settings.USER_DATA_DIR


def main():
    print("=" * 60)
    print("  ZeroKey One-Time Login Helper")
    print("=" * 60)
    print(f"Profile directory: {USER_DATA_DIR}")
    print(f"Browser channel:   {settings.BROWSER_CHANNEL}")
    print("\nLaunching browser...")

    os.makedirs(USER_DATA_DIR, exist_ok=True)

    with sync_playwright() as p:
        launch_kwargs = build_launch_kwargs(USER_DATA_DIR, headless=False)

        try:
            context = p.chromium.launch_persistent_context(
                channel=settings.BROWSER_CHANNEL,
                **launch_kwargs
            )
        except Exception:
            # Fallback to Playwright's bundled Chromium
            context = p.chromium.launch_persistent_context(**launch_kwargs)

        page = context.pages[0] if context.pages else context.new_page()
        
        print("Navigating to https://chatgpt.com ...")
        try:
            page.goto("https://chatgpt.com", wait_until="domcontentloaded", timeout=60000)
        except Exception as e:
            print(f"Notice: Page navigation reached timeout ({e}), but browser is open.")

        print("\n" + "*" * 60)
        print(" ACTION REQUIRED:")
        print(" 1. In the browser window that just opened, log into ChatGPT.")
        print(" 2. Complete any Cloudflare check, CAPTCHA, or 2FA if prompted.")
        print(" 3. Verify that you see the normal ChatGPT prompt box.")
        print(" 4. Return to this console and press [ENTER] to save & exit.")
        print("*" * 60 + "\n")

        try:
            input("Press [Enter] after you have successfully logged in: ")
        except (KeyboardInterrupt, EOFError):
            pass

        print("Saving session data to user_data directory...")
        context.close()
        print("Session successfully saved! You can now start the API server with:")
        print("  python run.py")

if __name__ == "__main__":
    main()
