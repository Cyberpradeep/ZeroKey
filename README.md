# ZeroKey: Free ChatGPT-to-OpenAI API Bridge (v2.0)

[![Status](https://img.shields.io/badge/Status-Operational-green.svg)]()
[![API Spec](https://img.shields.io/badge/API-OpenAI%20v1%20Compatible-blue.svg)]()
[![Architecture](https://img.shields.io/badge/Architecture-Modular-orange.svg)]()
[![Privacy](https://img.shields.io/badge/Privacy-100%25%20Local-purple.svg)]()
[![License](https://img.shields.io/badge/License-MIT-lightgrey.svg)]()

> **Quick Summary**  
> ZeroKey turns your personal ChatGPT web subscription into a **100% free, unlimited, local OpenAI-compatible API key** (`http://127.0.0.1:8088/v1`).  
> Point any Python script, AI agent framework (LangChain, AutoGen, CrewAI), or IDE assistant directly to localhost and execute prompts with zero per-token cost, full privacy, system prompt persistence, synthetic SSE streaming, and structured tool calling.

> **Disclaimer:** ZeroKey is intended for **local, personal, and educational use only**. Automating web UIs (`chatgpt.com`, `gemini.google.com`) may be affected by frontend UI changes, rate limits, Cloudflare checks, or the respective platform's Terms of Service. Do not expose this server directly to the public internet.

---

## What Is This?

When building AI apps, developers typically face two obstacles:
1. **Paid OpenAI API keys** incur recurring per-token fees that escalate quickly during multi-turn agent loops or large document processing.
2. **ChatGPT web accounts** offer unlimited usage, but do not provide an API key for custom code or third-party agent tools.

**ZeroKey bridges this gap.** It runs a persistent, automated Playwright Chromium engine on your machine. When your code sends an OpenAI request to `http://127.0.0.1:8088/v1`, ZeroKey drives your local ChatGPT session in the background and returns structured, standardized OpenAI responses.

---

## Visual Architecture & Flow

```
+-------------------------------------------------------------------------------+
|                             YOUR LOCAL MACHINE                                |
|                                                                               |
|  +--------------------------+                   +--------------------------+  |
|  |   Your Application /     |                   |    ZeroKey Bridge        |  |
|  |   AI Agent Framework     |                   |    (FastAPI - Port 8088) |  |
|  |                          |                   |                          |  |
|  | - Python OpenAI SDK      | === HTTP /v1 ===> | - Standard /v1 Endpoints |  |
|  | - LangChain / AutoGen    | <== JSON Spec === | - System Prompt Framing  |  |
|  | - CrewAI / Custom Agents |                   | - Tool Call JSON Parser  |  |
|  | - Cursor / Continue IDE  |                   +------------+-------------+  |
|  +--------------------------+                                |                |
|                                                     Playwright Control        |
|                                                              v                |
|                                                 +--------------------------+  |
|                                                 |   Automated Chromium     |  |
|                                                 |   (Session: ./user_data) |  |
|                                                 |                          |  |
|                                                 | - Unthrottled Background |  |
|                                                 | - Think Mode Controller  |  |
|                                                 | - Web Search & Uploads   |  |
|                                                 +------------+-------------+  |
+--------------------------------------------------------------|----------------+
                                                               | Direct TLS Web
                                                               v Session (HTTPS)
                                                  +--------------------------+
                                                  |    ChatGPT Web Service   |
                                                  |    (chatgpt.com)         |
                                                  +--------------------------+
```

```mermaid
sequenceDiagram
    autonumber
    participant App as Your App / AI Agent
    participant Bridge as ZeroKey (/v1 Server)
    participant Browser as Local Chromium Engine
    participant Web as ChatGPT Web

    App->>Bridge: POST /v1/chat/completions (messages, tools)
    Bridge->>Bridge: Compile system prompts & format tool schemas
    Bridge->>Browser: Inject prompt & trigger toggles (Think/Search)
    Browser->>Web: Transmit via authenticated session
    Web-->>Browser: Stream response text & tokens
    Browser->>Bridge: Capture completion & detect stop state
    Bridge->>Bridge: Parse structured tool_calls or markdown text
    Bridge-->>App: Return OpenAI-compliant JSON response
```

---

## What Can You Do With This?

- **Run Autonomous Multi-Turn AI Agents**: Connect LangChain, CrewAI, or AutoGen. Agents can query tools, receive observations, and run multi-step execution loops without API token costs.
- **Drop-in IDE Coding Assistant**: Configure tools like Cursor, Continue.dev, or Roo Code with `base_url="http://127.0.0.1:8088/v1"` for unlimited coding assistance.
- **Access Reasoning & Think Mode**: Enable deep reasoning dynamically via request parameters for complex logic and math problems.
- **Multimodal Image & Document Analysis**: Attach local PDFs, photos, or base64 vision images directly to your completion requests.
- **Process High-Volume Pipelines**: Run bulk document summarization, data extraction, and scraping workflows without monitoring token budgets.

---

## Key Advantages at a Glance

| Feature | Official Paid API | Cloud Relays (e.g. ApiBeam) | ZeroKey (v2.0) |
| :--- | :--- | :--- | :--- |
| **Token Cost** | Pay-per-token ($$$) | Subscription fee | **$0 (Uses your web account)** |
| **Data Privacy** | Cloud hosted | Routed through third party | **100% Local (127.0.0.1)** |
| **System Prompts** | Supported | Frequently stripped/ignored | **Supported (Framed & persisted)** |
| **Structured Tools** | Supported | Not supported | **Supported (OpenAI tool_calls)** |
| **Multi-Turn Loops** | Supported | Fails on state loss | **Supported (Agent-ready)** |
| **Reasoning Mode** | Separate paid models | Not accessible | **Supported (Think toggle)** |
| **Background Run** | Cloud API | Remote server | **Unthrottled Chromium flags** |
| **Setup Complexity** | API key setup | Cloud proxy setup | **1-click local launcher** |

---

## Repository Structure

```
ZeroKey/
├── config/
│   ├── settings.py              # Environment configuration loader (.env)
│   ├── logger.py                # Structured rotating logger (structlog)
│   └── selectors.py             # Multi-tier DOM selectors for ChatGPT UI
├── core/
│   ├── browser_manager.py       # Persistent Chromium lifecycle and shared launch options
│   ├── prompt_compiler.py       # Prompt/delta compiler and validated tool-call parser
│   └── file_uploader.py         # Validated attachment handler, MIME sanitization & cleanup
├── providers/
│   ├── base_provider.py         # Abstract interface for LLM web providers
│   ├── chatgpt/
│   │   ├── provider.py          # Primary ChatGPT automation provider (with tool-call retry)
│   │   ├── toggles.py           # UI state controllers (Think, Search, Deep Research)
│   │   └── extractor.py         # Markdown extractor (strips code chrome, thoughts, citations)
│   └── gemini/
│       ├── provider.py          # Experimental Gemini web provider (BaseProvider impl)
│       └── selectors.py         # Multi-tier DOM selectors for gemini.google.com
├── server/
│   ├── app.py                   # FastAPI init, restricted CORS, optional auth & lifespan
│   ├── routes.py                # Endpoints for /api/chat and OpenAI /v1
│   └── schemas.py               # Pydantic models for validation and responses
├── tests/                       # Dedicated test suite
│   ├── test_unit_fixes.py       # Core unit regression tests
│   ├── test_offline_suite.py    # Offline unittest suite (mocked Playwright + FastAPI)
│   ├── test_client.py           # CLI test client with feature flag controls
│   ├── test_openai_sdk.py       # Official OpenAI Python SDK compatibility test
│   ├── test_system_and_tools.py # System instruction and function calling test
│   ├── test_full_agent_loop.py  # Multi-turn autonomous agent test with local tools
│   └── real_agent.py            # Autonomous travel booking demo agent
├── user_data/                   # Persistent authenticated browser session directory
├── temp_uploads/                # Staging folder for temporary decoded uploads (auto-cleaned)
├── logs/                        # Rotating JSON structured logs (zerokey.log)
├── .env                         # Local runtime environment variables
├── .env.example                 # Example environment configuration
├── login_helper.py              # Guided authentication utility
├── run.py                       # Application entry point and server launcher
├── requirements.txt             # Project dependencies
└── README.md                    # Project documentation
```

---

## Quickstart Guide

### 1. Installation
Install requirements and the Playwright Chromium browser:

```powershell
pip install -r requirements.txt
playwright install chromium
```

---

### 2. One-Time Authentication
Authenticate your ChatGPT session once:

```powershell
python login_helper.py
```

1. A browser window opens navigating to `https://chatgpt.com`.
2. Log into your account and complete any verification challenges.
3. Once the main prompt interface appears, return to the console and press **[Enter]**.
4. Your authenticated session is saved to `./user_data/`. You will not need to log in again.

---

### 3. Start the API Server
Launch the server with the 1-click launcher:

```powershell
python run.py
```

- **OpenAI Base URL**: `http://127.0.0.1:8088/v1`
- **Interactive Swagger Docs**: `http://127.0.0.1:8088/docs`
- **Health / Status Check**: `http://127.0.0.1:8088/api/status`

---

## Code Examples

### 1. Standard OpenAI SDK Drop-In
Point `base_url` to `http://127.0.0.1:8088/v1`:

```python
from openai import OpenAI

client = OpenAI(
    base_url="http://127.0.0.1:8088/v1",
    api_key="local"
)

response = client.chat.completions.create(
    model="chatgpt",
    messages=[
        {"role": "system", "content": "You are a senior systems architect."},
        {"role": "user", "content": "Explain event-driven architecture in two sentences."}
    ]
)

print(response.choices[0].message.content)
```

---

### 2. Structured Function Calling (Tools)
Pass standard OpenAI tool definitions:

```python
from openai import OpenAI

client = OpenAI(base_url="http://127.0.0.1:8088/v1", api_key="local")

tools = [
    {
        "type": "function",
        "function": {
            "name": "query_database",
            "description": "Execute a read-only SQL query against the metrics database.",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "SQL query string"}
                },
                "required": ["query"]
            }
        }
    }
]

response = client.chat.completions.create(
    model="chatgpt",
    messages=[{"role": "user", "content": "What was our highest latency service yesterday?"}],
    tools=tools
)

choice = response.choices[0]
if choice.finish_reason == "tool_calls":
    for tool_call in choice.message.tool_calls:
        print(f"Call Function: {tool_call.function.name}")
        print(f"Arguments:     {tool_call.function.arguments}")
```

---

### 3. Native REST API (`/api/chat`)
Access native feature toggles directly via HTTP:

```bash
curl -X POST http://127.0.0.1:8088/api/chat \
  -H "Content-Type: application/json" \
  -d '{
    "prompt": "Evaluate the stability of perovskite solar cells under high humidity.",
    "think": true,
    "web_search": true,
    "deep_research": false,
    "files": [],
    "new_chat": false
  }'
```

---

## Test Suite

All tests reside in [`tests/`](tests) and can be executed independently:

```powershell
# Offline automated test suite (no browser required)
python -m unittest tests/test_offline_suite.py -v
python tests/test_unit_fixes.py

# Interactive CLI client with toggle flags
python tests/test_client.py "Explain quantum entanglement" --think

# Standard OpenAI Python SDK verification
python tests/test_openai_sdk.py

# System instruction and tool calling verification
python tests/test_system_and_tools.py

# Full autonomous multi-turn agent loop with local Python execution
python tests/test_full_agent_loop.py

# Autonomous travel booking demo agent (in-memory catalog)
python tests/real_agent.py
```

---

## Configuration Reference

Settings in [`.env`](.env.example):

| Parameter | Type | Default | Description |
| :--- | :--- | :--- | :--- |
| `HOST` | string | `127.0.0.1` | Host address to bind the API server. |
| `PORT` | integer | `8088` | Port number for the API server. |
| `PROVIDER` | string | `chatgpt` | Active provider: `chatgpt` (default) or `gemini` (experimental). |
| `CONVERSATION_MODE` | string | `auto` | Default chat strategy when `new_chat` is omitted: `auto` (reuse on matching history, reset on new/diverged), `new_chat` (always fresh + full context), or `reuse` (always stay in current chat). |
| `CORS_ORIGINS` | string (CSV) | `http://127.0.0.1:8088,http://localhost:8088` | Allowed browser CORS origins. |
| `ZEROKEY_API_KEY` | string | *(empty)* | Optional bearer token enforced on `/api/*` and `/v1/*` when set. |
| `ALLOW_LOCAL_FILE_PATHS` | boolean | `false` | Allow uploading local filesystem paths (keep `false` unless explicitly needed). |
| `ALLOWED_UPLOAD_DIRS` | string (CSV) | `temp_uploads` | Allowed root directories when `ALLOW_LOCAL_FILE_PATHS=true`. |
| `HEADLESS` | boolean | `false` | Run browser visibly (`false`) or headlessly (`true`). Visible mode is recommended to prevent Cloudflare challenges. |
| `BROWSER_CHANNEL` | string | `chrome` | Browser binary channel (`chrome` uses local Chrome, falls back to Chromium). |
| `TIMEOUT_SECONDS` | integer | `180` | Request timeout ceiling in seconds. |
| `LOG_LEVEL` | string | `INFO` | Logging level (`DEBUG`, `INFO`, `WARNING`, `ERROR`). |
| `LOGS_DIR` | string | `logs` | Directory for rotating JSON log files (`zerokey.log`). |

> **Notes:**
> - `stream=true` emits **synthetic SSE** (`chat.completion.chunk` + `data: [DONE]`) wrapping the completed response so streaming IDE/framework clients work cleanly.
> - `temperature` is accepted for SDK compatibility and ignored by web UIs.
> - `PROVIDER=gemini` is **experimental** (implements `BaseProvider` and passes offline tests; live DOM selectors on `gemini.google.com` may need updates).
> - See [CONTRIBUTING.md](CONTRIBUTING.md) for running offline tests and submitting updated selectors when a web UI changes.

---

## Background Throttling Prevention

Operating systems throttle background Chromium processes when windows are minimized, which can cause web stream generation to pause. 

ZeroKey initializes Chromium with OS-level flags in [`core/browser_manager.py`](core/browser_manager.py) to prevent throttling:
- `--disable-background-timer-throttling`
- `--disable-backgrounding-occluded-windows`
- `--disable-renderer-backgrounding`
- `--disable-component-update`

The browser window can remain minimized without slowing down active requests.

---

## License

MIT License. Developed for local development, research, and self-hosted AI agent workflows.
