"""
DOM Selectors for Gemini Web Interface (gemini.google.com).
EXPERIMENTAL: Verify against your live Gemini web UI if selectors change.
"""

GEMINI_URL = "https://gemini.google.com/app"
GEMINI_HOST = "gemini.google.com"

PROMPT_INPUT = [
    'rich-textarea div[contenteditable="true"][role="textbox"]',
    'div[contenteditable="true"][aria-label*="prompt"]',
    'div[contenteditable="true"][role="textbox"]',
    'textarea[aria-label*="prompt"]',
]

SEND_BUTTON = [
    'button[aria-label="Send message"]',
    'button[aria-label*="Send"]',
    'button.send-button',
]

STOP_BUTTON = [
    'button[aria-label="Stop response"]',
    'button[aria-label*="Stop"]',
]

ASSISTANT_TURNS = [
    'model-response',
    'message-content',
    'div[data-test-id="model-response"]',
]

MARKDOWN_CONTAINERS = [
    '.markdown.markdown-main-panel',
    '.markdown',
    '.model-response-text',
]

FILE_INPUT = 'input[type="file"]'
