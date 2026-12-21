"""
Prompt and Tool Calling Compiler.
Compiles System Instructions, Tool Schemas, and Conversation History into
effective prompts (full or continuation delta), and parses validated tool-call
responses into standard OpenAI format.
"""

import re
import json
import uuid
import hashlib
from typing import List, Dict, Any, Optional, Tuple, Set
from config.logger import get_logger

logger = get_logger("prompt_compiler")


def get_declared_tool_names(tools: Optional[List[Dict[str, Any]]]) -> List[str]:
    """Extracts declared function names from OpenAI-format tool definitions."""
    if not tools:
        return []
    names: List[str] = []
    for tool in tools:
        if not isinstance(tool, dict):
            continue
        fn_obj = tool.get("function") if isinstance(tool.get("function"), dict) else {}
        fn_name = fn_obj.get("name") or tool.get("name")
        if fn_name and isinstance(fn_name, str) and fn_name not in names:
            names.append(fn_name)
    return names


def is_tool_calling_disabled(tool_choice: Any) -> bool:
    return isinstance(tool_choice, str) and tool_choice.strip().lower() == "none"


def format_tool_choice_instruction(tool_choice: Any) -> Optional[str]:
    """Translates OpenAI tool_choice values into explicit routing instructions."""
    if tool_choice is None:
        return None
    if isinstance(tool_choice, str):
        lc = tool_choice.strip().lower()
        if lc == "required":
            return "IMPORTANT: You MUST invoke at least one of the listed tools in your response."
        if lc == "none":
            return None
        return None
    if isinstance(tool_choice, dict):
        fn_obj = tool_choice.get("function") if isinstance(tool_choice.get("function"), dict) else {}
        fn_name = fn_obj.get("name")
        if fn_name:
            return f'IMPORTANT: You MUST invoke the specific tool "{fn_name}" in your response.'
    return None


def compute_history_fingerprint(messages: List[Dict[str, Any]]) -> str:
    """Computes a stable fingerprint for a message sequence prefix."""
    serialized = json.dumps(messages, sort_keys=True, default=str, ensure_ascii=False)
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()[:24]


def _extract_message_text_and_files(msg: Dict[str, Any]) -> Tuple[str, List[str]]:
    raw_content = msg.get("content", "")
    files: List[str] = []
    text_content = ""
    if isinstance(raw_content, str):
        text_content = raw_content
    elif isinstance(raw_content, list):
        parts = []
        for item in raw_content:
            if not isinstance(item, dict):
                continue
            if item.get("type") == "text":
                parts.append(item.get("text", ""))
            elif item.get("type") == "image_url":
                img_obj = item.get("image_url") if isinstance(item.get("image_url"), dict) else {}
                url = img_obj.get("url", "")
                if url:
                    files.append(url)
        text_content = "\n".join(parts)
    return text_content, files


def compile_messages(
    messages: List[Dict[str, Any]],
    system_prompt: Optional[str] = None,
    tools: Optional[List[Dict[str, Any]]] = None,
    tool_choice: Any = None,
    delta_only: bool = False,
) -> Tuple[str, List[str]]:
    """
    Compiles an array of OpenAI messages, system prompts, and tool definitions
    into an optimized ChatGPT prompt string and a list of image/file paths.

    When delta_only=True and an assistant message exists, only messages AFTER
    the last assistant turn are compiled so continuation requests in the same
    ChatGPT conversation do not duplicate system instructions or prior history.
    """
    system_instructions: List[str] = []
    if system_prompt and not delta_only:
        system_instructions.append(system_prompt.strip())

    # For continuation turns, slice to messages after the most recent assistant message
    effective_messages = messages
    is_delta = False
    if delta_only:
        last_assistant_idx = -1
        for idx, msg in enumerate(messages):
            if msg.get("role") == "assistant":
                last_assistant_idx = idx
        if last_assistant_idx != -1 and last_assistant_idx < len(messages) - 1:
            effective_messages = messages[last_assistant_idx + 1 :]
            is_delta = True

    history_parts: List[str] = []
    latest_user_prompt = ""
    files: List[str] = []
    has_tool_results = False

    for i, msg in enumerate(effective_messages):
        role = msg.get("role", "user")
        text_content, msg_files = _extract_message_text_and_files(msg)
        files.extend(msg_files)

        if role == "system":
            if not is_delta and text_content.strip():
                system_instructions.append(text_content.strip())
        elif role == "tool":
            has_tool_results = True
            tool_call_id = msg.get("tool_call_id", "unknown")
            tool_name = msg.get("name")
            label = f"{tool_name} ({tool_call_id})" if tool_name else tool_call_id
            history_parts.append(f"[TOOL RESULT for {label}]:\n{text_content}")
        elif role == "assistant":
            tool_calls = msg.get("tool_calls")
            if tool_calls:
                history_parts.append(f"Assistant [Tool Call]: {json.dumps(tool_calls)}")
            else:
                history_parts.append(f"Assistant: {text_content}")
        elif role == "user":
            if i == len(effective_messages) - 1:
                latest_user_prompt = text_content
            else:
                history_parts.append(f"User: {text_content}")

    if not latest_user_prompt:
        if has_tool_results:
            latest_user_prompt = (
                "Using the tool results above, either invoke any additional required tool(s) "
                "using the JSON tool_calls format or provide the final complete answer to the user's request."
            )
        elif not history_parts and not system_instructions:
            return "", files

    composite_sections: List[str] = []

    # 1. System Instructions Block (full turns only)
    if system_instructions and not is_delta:
        joined_system = "\n\n".join(system_instructions)
        composite_sections.append(
            f"[SYSTEM INSTRUCTION]\n{joined_system}\n[/SYSTEM_INSTRUCTION]"
        )

    # 2. Tool Definitions Block (full turns only, omitted if tool_choice == "none")
    include_tools = bool(tools) and not is_tool_calling_disabled(tool_choice)
    if include_tools and not is_delta:
        tools_str = json.dumps(tools, indent=2)
        choice_note = format_tool_choice_instruction(tool_choice)
        choice_line = f"\n6. {choice_note}" if choice_note else ""
        composite_sections.append(
            "[EXTERNAL TOOL CALLING PROTOCOL]\n"
            "An external Python client is sending you this prompt and will parse your text reply "
            "to execute local functions on your behalf, then send the results back in the next message.\n"
            "You do NOT need any native ChatGPT plugin or connection for this — simply output the JSON "
            "text block below so the client can run the function.\n\n"
            f"AVAILABLE LOCAL FUNCTIONS (JSON Schema):\n{tools_str}\n\n"
            "STRICT RULES:\n"
            "1. Whenever a function above can satisfy all or part of the user's request, reply ONLY with "
            "a ```json code block containing `tool_calls`. Do NOT include any other text before or after it.\n"
            "2. Do NOT use your own built-in web search or answer from memory when a listed function covers "
            "the query (even for prices, weather, status, or lookup questions).\n"
            "3. Do NOT say that tools or functions are unavailable, disconnected, or not accessible in this session — "
            "they are executed locally by the caller's Python harness when you emit the JSON block.\n"
            "4. If all `required` parameters for a function are present in the user's request, invoke it immediately. "
            "Do NOT ask follow-up questions for optional/unlisted details (like dates not in the schema).\n"
            "5. Exact required output format when calling one or more functions:\n"
            "```json\n"
            "{\n"
            '  "tool_calls": [\n'
            '    {"name": "function_name", "arguments": {"required_param": "value"}}\n'
            "  ]\n"
            "}\n"
            "```\n"
            "Example: if a function `get_weather` requires `city` and the user asks about Tokyo, output ONLY:\n"
            '```json\n{"tool_calls": [{"name": "get_weather", "arguments": {"city": "Tokyo"}}]}\n```'
            f"{choice_line}\n"
            "[/EXTERNAL TOOL CALLING PROTOCOL]"
        )
    elif include_tools and is_delta:
        choice_note = format_tool_choice_instruction(tool_choice)
        if choice_note:
            composite_sections.append(choice_note)

    # 3. Conversation History / New Tool Results
    if history_parts:
        history_str = "\n\n".join(history_parts)
        header = "[NEW TOOL RESULTS]" if is_delta and has_tool_results else "[PREVIOUS CONVERSATION]"
        footer = "[/NEW TOOL RESULTS]" if is_delta and has_tool_results else "[/PREVIOUS CONVERSATION]"
        composite_sections.append(f"{header}\n{history_str}\n{footer}")

    # 4. User Prompt / Continuation Instruction
    if latest_user_prompt:
        composite_sections.append(latest_user_prompt)

    final_prompt = "\n\n".join(composite_sections)
    return final_prompt, files


def _scan_json_with_key(text: str, key: str = '"tool_calls"') -> Optional[dict]:
    """Scans text for the outermost valid JSON object enclosing key."""
    idx = text.find(key)
    while idx != -1:
        start = text.rfind("{", 0, idx)
        while start != -1:
            depth = 0
            in_string = False
            escape = False
            for i in range(start, len(text)):
                ch = text[i]
                if escape:
                    escape = False
                    continue
                if ch == "\\":
                    escape = True
                    continue
                if ch == '"':
                    in_string = not in_string
                    continue
                if not in_string:
                    if ch == "{":
                        depth += 1
                    elif ch == "}":
                        depth -= 1
                        if depth == 0:
                            candidate = text[start : i + 1]
                            try:
                                parsed = json.loads(candidate)
                                if isinstance(parsed, dict) and isinstance(parsed.get("tool_calls"), list):
                                    return parsed
                            except Exception:
                                pass
                            break
            start = text.rfind("{", 0, start)
        idx = text.find(key, idx + len(key))
    return None


def extract_json_object(text: str) -> Optional[dict]:
    """
    Extracts a valid JSON object containing tool_calls.
    Tries raw text first, falling back to markdown-unescaped text only if needed
    so valid JSON string escapes are never corrupted.
    """
    normalized = text.replace("\r", "")
    parsed = _scan_json_with_key(normalized)
    if parsed is not None:
        return parsed

    unescaped = normalized.replace(r"\_", "_").replace(r"\*", "*")
    if unescaped != normalized:
        return _scan_json_with_key(unescaped)
    return None


def _normalize_arguments(fn_args: Any) -> str:
    if fn_args is None or fn_args == "" or fn_args == "None":
        return "{}"
    if isinstance(fn_args, (dict, list)):
        return json.dumps(fn_args)
    if isinstance(fn_args, (bool, int, float)):
        return json.dumps({"value": fn_args})
    s = str(fn_args).strip()
    if not s or s == "None":
        return "{}"
    try:
        json.loads(s)
        return s
    except Exception:
        return json.dumps({"raw_value": s})


_TOOL_REFUSAL_PATTERNS = (
    "not connected in this session",
    "not connected",
    "can't execute",
    "cannot execute",
    "don't have access to",
    "do not have access to",
    "unable to call",
    "unable to execute",
    "no access to external",
    "cannot call local",
)


def should_retry_tool_call(response_text: str, tool_choice: Any = None) -> bool:
    """
    Returns True if a prose reply (with no parsed tool_calls) warrants a single
    formatting retry—either because tool_choice requires a call or because the
    model explicitly refused claiming tools are disconnected/unavailable.
    """
    if isinstance(tool_choice, str) and tool_choice.strip().lower() == "required":
        return True
    if isinstance(tool_choice, dict):
        return True
    if not response_text:
        return False
    lowered = response_text.lower()
    return any(pat in lowered for pat in _TOOL_REFUSAL_PATTERNS)


def build_tool_call_retry_prompt(
    allowed_tool_names: List[str],
    tool_choice: Any = None,
) -> str:
    """Builds a concise one-shot follow-up prompt requesting JSON-only tool_calls."""
    names_str = ", ".join(allowed_tool_names)
    choice_note = format_tool_choice_instruction(tool_choice)
    extra = f"\n{choice_note}" if choice_note else ""
    return (
        "Your previous reply did not contain a valid JSON `tool_calls` block. "
        "Do NOT explain, refuse, or mention tool availability—just output the JSON block "
        "so the caller's Python script can execute it.\n"
        f"Allowed function name(s): {names_str}.{extra}\n"
        "Respond with ONLY:\n"
        "```json\n"
        '{"tool_calls": [{"name": "function_name", "arguments": {"param": "value"}}]}\n'
        "```"
    )


def parse_tool_calls(
    response_text: str,
    allowed_tool_names: Optional[List[str]] = None,
) -> Optional[List[Dict[str, Any]]]:
    """
    Inspects response text to see if ChatGPT emitted a structured tool_calls JSON block.
    Returns standard OpenAI tool_calls list if detected, else None.

    When allowed_tool_names is provided, only tool calls whose name is in that list
    are accepted (preventing false positives from code snippets or prose).
    If allowed_tool_names is an empty list, returns None immediately.
    """
    if not response_text:
        return None

    allowed_set: Optional[Set[str]] = None
    if allowed_tool_names is not None:
        allowed_set = {n for n in allowed_tool_names if n}
        if not allowed_set:
            return None

    data = extract_json_object(response_text)
    if data and isinstance(data.get("tool_calls"), list):
        raw_calls = data["tool_calls"]
        standardized_calls = []
        for call in raw_calls:
            if not isinstance(call, dict):
                continue
            fn_obj = call.get("function") if isinstance(call.get("function"), dict) else {}
            fn_name = call.get("name") or fn_obj.get("name")
            if not fn_name or not isinstance(fn_name, str):
                continue
            if allowed_set is not None and fn_name not in allowed_set:
                logger.warning("Ignoring undeclared tool call from model", tool_name=fn_name)
                continue

            if "arguments" in call:
                fn_args = call["arguments"]
            elif "arguments" in fn_obj:
                fn_args = fn_obj["arguments"]
            else:
                fn_args = {}

            args_str = _normalize_arguments(fn_args)
            call_id = f"call_{uuid.uuid4().hex[:12]}"
            standardized_calls.append({
                "id": call_id,
                "type": "function",
                "function": {
                    "name": fn_name,
                    "arguments": args_str,
                },
            })

        if standardized_calls:
            logger.info("Successfully parsed tool call(s) from ChatGPT response", count=len(standardized_calls))
            return standardized_calls

    # Fallback: detect inline function calls e.g. `tool_name({"arg": "val"})`
    inline_pattern = r'`?([a-zA-Z_][a-zA-Z0-9_]*)\s*\(\s*(\{.*?\})\s*\)`?'
    inline_matches = re.findall(inline_pattern, response_text)
    if inline_matches:
        fallback_calls = []
        for fn_name, args_str in inline_matches:
            if allowed_set is not None and fn_name not in allowed_set:
                continue
            try:
                json.loads(args_str)
                call_id = f"call_{uuid.uuid4().hex[:12]}"
                fallback_calls.append({
                    "id": call_id,
                    "type": "function",
                    "function": {
                        "name": fn_name,
                        "arguments": args_str,
                    },
                })
            except Exception:
                continue
        if fallback_calls:
            logger.info("Successfully parsed inline function call(s) from ChatGPT response", count=len(fallback_calls))
            return fallback_calls

    return None
