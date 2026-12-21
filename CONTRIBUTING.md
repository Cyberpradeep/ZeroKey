# Contributing to ZeroKey

Thanks for your interest in improving ZeroKey! Contributions are very welcome—especially updated DOM selectors, bug fixes, tests, and new providers.

## Local Setup

```powershell
python -m venv .venv
.\.venv\Scripts\activate
pip install -r requirements.txt
```

(Only install Playwright Chromium if Google Chrome is not installed locally: `playwright install chromium`.)

## Running Offline Tests (No Browser Required)

Always run the offline suite before opening a PR:

```powershell
python -m py_compile run.py login_helper.py config/*.py core/*.py providers/*.py providers/chatgpt/*.py providers/gemini/*.py server/*.py
python tests/test_unit_fixes.py
python -m unittest tests/test_offline_suite.py -v
```

*(On PowerShell, pass explicit file paths to `py_compile` rather than `*` globs.)*

## When a ChatGPT (or Gemini) Selector Breaks

Web UIs change frequently. Most breakage comes from a selector in:
- [config/selectors.py](config/selectors.py) (ChatGPT)
- [providers/gemini/selectors.py](providers/gemini/selectors.py) (Gemini)

To fix a selector:
1. Open the target site in DevTools and inspect the changed element (prefer `aria-label`, `role`, `data-*` attributes, or semantic tags over hashed CSS classes).
2. Add the **new selector at the top** of the corresponding list—keep older selectors below as fallbacks unless they cause false matches.
3. Add or update a regression test in [tests/test_offline_suite.py](tests/test_offline_suite.py).
4. Note the date you tested it in your PR description.

## Adding a New Provider

1. Create `providers/<name>/` implementing `BaseProvider` from [providers/base_provider.py](providers/base_provider.py).
2. Reuse `BrowserManager`, `FileUploader`, and `core/prompt_compiler.py`.
3. Register the provider in [providers/\_\_init\_\_.py](providers/__init__.py).
4. Add offline tests verifying `get_provider("<name>")` and prompt/tool handling.

## Security Guidelines

- Never commit `user_data/`, `.env`, cookies, logs, or tokens.
- Keep `ALLOW_LOCAL_FILE_PATHS=false` by default and do not widen default `CORS_ORIGINS` to `*`.
- When running PRs touching `server/`, `core/file_uploader.py`, or `config/settings.py`, include negative security tests.
