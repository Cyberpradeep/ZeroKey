"""
FastAPI route definitions for native endpoints and OpenAI SDK compatibility.
"""

import json
import time
import uuid
from typing import Any, Dict, Iterator, List, Optional, Tuple
from fastapi import APIRouter, HTTPException, status
from fastapi.responses import StreamingResponse
from config.settings import settings
from config.logger import get_logger
from core import prompt_compiler
from providers import get_provider
from providers.chatgpt.extractor import ChatGPTRateLimitError, ChatGPTUIError
from server.schemas import (
    ChatRequest, ChatResponse, StatusResponse,
    OpenAICompletionRequest, OpenAICompletionResponse, OpenAIChoice
)

logger = get_logger("server.routes")
router = APIRouter()
provider = get_provider(settings.PROVIDER)

VALID_CONVERSATION_MODES = ("auto", "new_chat", "reuse")


def resolve_conversation_strategy(
    raw_msgs: List[Dict[str, Any]],
    request_new_chat: Optional[bool],
    last_fp: Optional[str],
    mode: Optional[str] = None,
) -> Tuple[bool, bool, str]:
    """
    Decides (is_new_chat, use_delta, effective_mode) for /v1/chat/completions.
    Explicit request.new_chat always overrides CONVERSATION_MODE.
    """
    last_assistant_idx = -1
    for idx, msg in enumerate(raw_msgs):
        if msg.get("role") == "assistant":
            last_assistant_idx = idx

    effective_mode = (mode if mode is not None else settings.CONVERSATION_MODE or "auto").strip().lower()
    if effective_mode not in VALID_CONVERSATION_MODES:
        logger.warning(
            "Invalid CONVERSATION_MODE; falling back to 'auto'",
            configured_mode=effective_mode,
        )
        effective_mode = "auto"

    # Explicit per-request override always wins
    if request_new_chat is True:
        return True, False, effective_mode
    if request_new_chat is False:
        return False, (last_assistant_idx != -1), effective_mode

    # Apply configured CONVERSATION_MODE
    if effective_mode == "new_chat":
        return True, False, effective_mode
    if effective_mode == "reuse":
        return False, (last_assistant_idx != -1), effective_mode

    # Default 'auto': reuse tab on matching prefix fingerprint, else start fresh
    if last_assistant_idx == -1:
        return True, False, effective_mode
    prefix_fp = prompt_compiler.compute_history_fingerprint(raw_msgs[:last_assistant_idx])
    if last_fp and prefix_fp == last_fp:
        return False, True, effective_mode
    return True, False, effective_mode


def _iter_synthetic_sse(
    completion_id: str,
    created: int,
    model: str,
    message_payload: Dict[str, Any],
    finish_reason: str,
) -> Iterator[str]:
    """
    Emits OpenAI-compatible Server-Sent Events (chat.completion.chunk) wrapping
    a completed response so streaming IDE/framework clients work seamlessly.
    """
    base = {
        "id": completion_id,
        "object": "chat.completion.chunk",
        "created": created,
        "model": model,
    }

    first_delta: Dict[str, Any] = {"role": "assistant"}
    if message_payload.get("reasoning_content"):
        first_delta["reasoning_content"] = message_payload["reasoning_content"]

    if message_payload.get("tool_calls"):
        indexed_calls = []
        for idx, tc in enumerate(message_payload["tool_calls"]):
            indexed_calls.append({"index": idx, **tc})
        first_delta["tool_calls"] = indexed_calls
    else:
        first_delta["content"] = message_payload.get("content") or ""

    yield f"data: {json.dumps({**base, 'choices': [{'index': 0, 'delta': first_delta, 'finish_reason': None}]})}\n\n"
    yield f"data: {json.dumps({**base, 'choices': [{'index': 0, 'delta': {}, 'finish_reason': finish_reason}]})}\n\n"
    yield "data: [DONE]\n\n"


def _map_exception_to_http(exc: Exception, context: str = "Automation error") -> HTTPException:
    if isinstance(exc, HTTPException):
        return exc
    if isinstance(exc, TimeoutError):
        return HTTPException(
            status_code=status.HTTP_504_GATEWAY_TIMEOUT,
            detail=f"Generation timed out: {exc}",
        )
    if isinstance(exc, PermissionError):
        return HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=str(exc),
        )
    if isinstance(exc, ValueError):
        return HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        )
    if isinstance(exc, FileNotFoundError):
        return HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        )
    if isinstance(exc, ChatGPTRateLimitError):
        return HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=str(exc),
        )
    if isinstance(exc, ChatGPTUIError):
        return HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=str(exc),
        )
    return HTTPException(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        detail=f"{context}: {exc}",
    )


@router.get("/", tags=["Health"])
async def root():
    return {
        "service": "ZeroKey: Free ChatGPT-to-OpenAI API Bridge",
        "status": "online",
        "features": [
            "system_instructions",
            "tool_calls",
            "think_mode",
            "web_search",
            "deep_research",
            "attachments",
            "openai_v1_compatible"
        ],
        "documentation": "/docs"
    }


@router.get("/api/status", response_model=StatusResponse, tags=["Health"])
async def get_status():
    """Returns browser and ChatGPT interface readiness."""
    return await provider.is_ready()


@router.post("/api/new-chat", tags=["Chat"])
async def reset_chat():
    """Starts a fresh conversation."""
    try:
        await provider.new_chat()
        return {"status": "success", "message": "Conversation session reset."}
    except Exception as e:
        raise _map_exception_to_http(e, context="Failed to reset chat")


@router.post("/api/chat", response_model=ChatResponse, tags=["Chat"])
async def chat(request: ChatRequest):
    """
    Primary endpoint: sends prompt with optional System Instructions,
    Tools (Function Calling), Think mode, Web search, Deep research, and attachments.
    """
    try:
        timeout = request.timeout_seconds or settings.TIMEOUT_SECONDS
        if request.new_chat is None:
            mode = (settings.CONVERSATION_MODE or "auto").strip().lower()
            is_new_chat = (mode == "new_chat")
        else:
            is_new_chat = bool(request.new_chat)
        result = await provider.send_prompt(
            prompt=request.prompt,
            system_prompt=request.system_prompt,
            tools=request.tools,
            tool_choice=request.tool_choice,
            think=request.think,
            web_search=request.web_search,
            deep_research=request.deep_research,
            files=request.files,
            new_chat=is_new_chat,
            timeout_seconds=timeout,
        )
        return result
    except Exception as e:
        logger.exception("Error processing prompt")
        raise _map_exception_to_http(e, context="Automation error")


# --- OpenAI SDK Compatibility Endpoints (/v1) ---

@router.get("/v1/models", tags=["OpenAI Compatibility"])
async def list_models():
    """Returns unified model descriptor for OpenAI SDK compatibility."""
    active_provider = settings.PROVIDER
    owner = "google" if active_provider == "gemini" else "openai"
    return {
        "object": "list",
        "data": [
            {
                "id": active_provider,
                "object": "model",
                "created": 1700000000,
                "owned_by": owner
            }
        ]
    }


@router.post("/v1/chat/completions", response_model=OpenAICompletionResponse, tags=["OpenAI Compatibility"])
async def openai_chat_completions(request: OpenAICompletionRequest):
    """
    Drop-in endpoint for the official OpenAI SDK and agent tools (LangChain, AutoGen, CrewAI).
    Supports messages with role='system', role='tool', function calling via 'tools',
    and synthetic SSE streaming when stream=true.
    """
    try:
        if request.web_search and request.deep_research:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Cannot enable both 'web_search' and 'deep_research' simultaneously."
            )

        raw_msgs = [m.model_dump() for m in request.messages]

        # Determine whether to start a fresh chat or send only the delta into the active thread
        last_fp = getattr(provider, "last_conversation_fingerprint", None)
        is_new_chat, use_delta, effective_mode = resolve_conversation_strategy(
            raw_msgs=raw_msgs,
            request_new_chat=request.new_chat,
            last_fp=last_fp,
        )

        compiled_prompt, files = prompt_compiler.compile_messages(
            messages=raw_msgs,
            tools=request.tools,
            tool_choice=request.tool_choice,
            delta_only=use_delta,
        )

        if not compiled_prompt:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="No usable message content found in 'messages' array."
            )

        allowed_tool_names = None
        if request.tools and not prompt_compiler.is_tool_calling_disabled(request.tool_choice):
            allowed_tool_names = prompt_compiler.get_declared_tool_names(request.tools)

        timeout = request.timeout_seconds or settings.TIMEOUT_SECONDS

        logger.info(
            "Processing OpenAI chat completion",
            model=request.model,
            messages_count=len(request.messages),
            tools_count=len(request.tools or []),
            think=bool(request.think),
            conversation_mode=effective_mode,
            is_new_chat=is_new_chat,
            delta_only=use_delta,
        )

        # Call provider with pre-compiled prompt & allowed tool names for safe validation
        result = await provider.send_prompt(
            prompt=compiled_prompt,
            tool_choice=request.tool_choice,
            think=bool(request.think),
            web_search=bool(request.web_search),
            deep_research=bool(request.deep_research),
            files=files if files else None,
            new_chat=is_new_chat,
            timeout_seconds=timeout,
            already_compiled=True,
            allowed_tool_names=allowed_tool_names,
        )

        # Store fingerprint of incoming messages so the next continuation turn can match cleanly
        if hasattr(provider, "last_conversation_fingerprint"):
            provider.last_conversation_fingerprint = prompt_compiler.compute_history_fingerprint(raw_msgs)

        # Format OpenAI response
        message_payload: Dict[str, Any] = {
            "role": "assistant"
        }

        if result.get("tool_calls"):
            message_payload["content"] = None
            message_payload["tool_calls"] = result["tool_calls"]
            finish_reason = "tool_calls"
        else:
            message_payload["content"] = result["response"]
            finish_reason = "stop"

        if result.get("thought_process"):
            message_payload["reasoning_content"] = result["thought_process"]

        completion_model = request.model or settings.PROVIDER
        completion_id = f"chatcmpl-{uuid.uuid4().hex[:16]}"
        created_ts = int(time.time())

        logger.info(
            "OpenAI chat completion completed",
            finish_reason=finish_reason,
            tool_calls_count=len(result.get("tool_calls") or []),
            has_thought=bool(result.get("thought_process")),
            response_chars=len(result.get("response") or ""),
            stream=bool(request.stream),
        )

        if request.stream:
            return StreamingResponse(
                _iter_synthetic_sse(
                    completion_id=completion_id,
                    created=created_ts,
                    model=completion_model,
                    message_payload=message_payload,
                    finish_reason=finish_reason,
                ),
                media_type="text/event-stream",
                headers={
                    "Cache-Control": "no-cache",
                    "Connection": "keep-alive",
                    "X-Accel-Buffering": "no",
                },
            )

        return OpenAICompletionResponse(
            id=completion_id,
            created=created_ts,
            model=completion_model,
            choices=[
                OpenAIChoice(
                    index=0,
                    message=message_payload,
                    finish_reason=finish_reason
                )
            ]
        )
    except HTTPException:
        raise
    except Exception as e:
        logger.exception("Error in OpenAI chat completions endpoint")
        raise _map_exception_to_http(e, context="Automation error")
