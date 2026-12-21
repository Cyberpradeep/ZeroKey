"""
Centralized DOM Selectors for ChatGPT Web Interface.
Targets stable ARIA roles, data-testids, and UI text rather than volatile CSS classes.
"""

# Prompt Input Box (ProseMirror rich-text or standard textarea)
PROMPT_INPUT = [
    'div[role="textbox"][contenteditable="true"]',
    'div[role="textbox"][aria-label="Ask ChatGPT"]',
    '#prompt-textarea',
    'div[id="prompt-textarea"][contenteditable="true"]',
    'div[role="textbox"]',
    'textarea#prompt-textarea',
    'textarea#mobile-composer-prompt',
]

# Send Button (Submit arrow button when text is entered)
SEND_BUTTON = [
    'button[type="submit"][aria-label="Send"]',
    'button[aria-label="Send"]',
    'button[data-testid="send-button"]',
    'button[aria-label="Send prompt"]',
    'button[aria-label="Send message"]',
]

# Stop Generation Indicator (Appears during streaming)
STOP_BUTTON = [
    'button[aria-label="Stop"]',
    'button[data-testid="stop-button"]',
    'button[aria-label="Stop generating"]',
    'button[aria-label="Stop streaming"]',
]

# Think Mode Button (Inline on the right of the composer)
THINK_BUTTON = [
    'button:has-text("Think")',
    'button[aria-label*="Think"]',
    'button[data-testid="composer-think-button"]'
]

# Plus / Tools Button (Left side of prompt box, opens popup menu)
PLUS_BUTTON = [
    'button[aria-label="Add files and more"]',
    'button[aria-label="Create, upload, search and more"]',
    'button[aria-label*="Attach"]',
    'button[aria-label*="Add"]',
    'button:has-text("+")',
    'form button:has(svg):not([data-testid="send-button"]):not([data-testid="stop-button"]):not([aria-label="Send"]):not([aria-label="Stop"])'
]

# Plus Menu Popup Items
WEB_SEARCH_ITEM = [
    'div[role="menuitem"]:has-text("Web search")',
    'button:has-text("Web search")',
    'div:has-text("Web search"):not(:has(div))',
    'span:has-text("Web search")',
    '[data-testid="web-search-item"]'
]

DEEP_RESEARCH_ITEM = [
    'div[role="menuitem"]:has-text("Deep research")',
    'button:has-text("Deep research")',
    'div:has-text("Deep research"):not(:has(div))',
    'span:has-text("Deep research")',
    '[data-testid="deep-research-item"]'
]

ADD_FILES_ITEM = [
    'div[role="menuitem"]:has-text("Add photos & files")',
    'button:has-text("Add photos & files")',
    'div:has-text("Add photos & files"):not(:has(div))'
]

# Hidden File Input for attachments
FILE_INPUT = 'input[type="file"]'

# Upload loading indicator (attachment thumbnail progress)
FILE_LOADING_INDICATOR = [
    'div[data-testid="file-attachment-loading"]',
    '.file-attachment-loading',
    'svg.animate-spin'
]

# Assistant Message Turns (2026 DOM first, legacy fallbacks preserved)
ASSISTANT_TURNS = [
    'div[data-chatgpt-assistant-response]',
    'div[data-final-response]',
    'div[data-message-author-role="assistant"]',
    'article:has([data-message-author-role="assistant"])',
    '[data-testid^="conversation-turn-"]:has([data-message-author-role="assistant"])'
]

# Prose / Markdown text containers (2026 DOM first, legacy fallbacks preserved)
MARKDOWN_CONTAINERS = [
    '[data-markdown-text-style]',
    '.markdown.prose',
    '.markdown',
    'div.prose'
]

# Collapsible Thought Process container
THOUGHT_CONTAINERS = [
    'div[data-testid="thought-process"]',
    'button:has-text("Thought for")',
    'button:has-text("Thinking for")',
    'details:has-text("Thought")'
]

# Web Search Sources / Citations
SOURCE_CONTAINERS = [
    'button:has-text("Sources")',
    'a[data-testid="web-search-citation"]',
    'a.citation'
]

# Common Modal Dismissals
DISMISS_MODALS = [
    'button[aria-label="Close"]',
    'button:has-text("Dismiss")',
    'button:has-text("Stay logged out")',
    'button:has-text("Okay, let\'s go")',
    'button:has-text("Accept all")',
    'button:has-text("Reject non-essential")'
]

# Error Banners & Rate Limit Notices
# Scoped carefully so assistant message prose containing phrases like "Too many requests"
# or "Something went wrong" never triggers false-positive aborts.
ERROR_BANNERS = [
    'div[data-testid="error-message"]',
    'div.text-token-text-error',
    'div[role="alert"]',
    'main div.bg-red-500\\/10',
]

# Known ChatGPT error/rate-limit text patterns matched strictly on banner/alert elements
RATE_LIMIT_PATTERNS = [
    "you've reached our limit",
    "you have reached your limit",
    "too many requests",
    "usage cap",
    "rate limit",
    "at capacity",
]

UI_ERROR_PATTERNS = [
    "something went wrong",
    "conversation not found",
    "network error",
    "unable to load conversation",
    "there was an error generating a response",
    "failed to send",
]
