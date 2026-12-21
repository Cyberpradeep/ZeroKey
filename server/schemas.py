"""
Pydantic schemas for the REST API and OpenAI SDK compatibility.
Includes full support for System Instructions and Tool / Function Calls.
"""

import time
import uuid
from typing import List, Optional, Dict, Any, Union
from pydantic import BaseModel, Field

# --- Custom API Schemas ---

class ChatRequest(BaseModel):
    prompt: str = Field(..., description="The prompt or question to send", min_length=1)
    system_prompt: Optional[str] = Field(None, description="System instructions to guide persona, rules, and output style")
    think: bool = Field(False, description="Enable Think Mode (Reasoning)")
    web_search: bool = Field(False, description="Enable live Web search via '+' menu")
    deep_research: bool = Field(False, description="Enable Deep research via '+' menu")
    tools: Optional[List[Dict[str, Any]]] = Field(None, description="List of tool definitions for function calling")
    tool_choice: Optional[Union[str, Dict[str, Any]]] = Field(None, description="OpenAI-style tool choice ('auto', 'none', 'required', or specific function)")
    files: List[str] = Field(default_factory=list, description="List of base64 data URLs (or allowed local paths when opted in)")
    new_chat: Optional[bool] = Field(None, description="Explicit override; when omitted, follows CONVERSATION_MODE")
    timeout_seconds: Optional[int] = Field(None, description="Max seconds to wait for generation (defaults to TIMEOUT_SECONDS env)", ge=10, le=600)


class ChatResponse(BaseModel):
    prompt: str
    response: Optional[str] = None
    thought_process: Optional[str] = None
    tool_calls: Optional[List[Dict[str, Any]]] = None
    sources: List[str] = Field(default_factory=list)
    toggles: Dict[str, Any] = Field(default_factory=dict)
    finish_reason: str = "stop"
    status: str = "success"


class StatusResponse(BaseModel):
    browser_ready: bool
    current_url: Optional[str] = None
    input_ready: bool
    profile_dir: str


# --- OpenAI SDK Compatibility Schemas ---

class OpenAIMessage(BaseModel):
    role: str
    content: Optional[Union[str, List[Dict[str, Any]]]] = ""
    name: Optional[str] = None
    tool_call_id: Optional[str] = None
    tool_calls: Optional[List[Dict[str, Any]]] = None


class OpenAICompletionRequest(BaseModel):
    messages: List[OpenAIMessage]
    model: Optional[str] = Field("chatgpt", description="Accepted for SDK compatibility, model is unified")
    tools: Optional[List[Dict[str, Any]]] = None
    tool_choice: Optional[Union[str, Dict[str, Any]]] = None
    think: Optional[bool] = False
    web_search: Optional[bool] = False
    deep_research: Optional[bool] = False
    stream: Optional[bool] = False
    temperature: Optional[float] = Field(1.0, description="Accepted for SDK compatibility; ignored by ChatGPT Web UI")
    new_chat: Optional[bool] = Field(None, description="Explicit override: start a fresh chat session")
    timeout_seconds: Optional[int] = Field(None, description="Optional override for generation timeout", ge=10, le=600)


class OpenAIChoice(BaseModel):
    index: int = 0
    message: Dict[str, Any]
    finish_reason: str = "stop"


class OpenAICompletionResponse(BaseModel):
    id: str = Field(default_factory=lambda: f"chatcmpl-{uuid.uuid4().hex[:16]}")
    object: str = "chat.completion"
    created: int = Field(default_factory=lambda: int(time.time()))
    model: str = "chatgpt"
    choices: List[OpenAIChoice]
    usage: Dict[str, int] = Field(
        default_factory=lambda: {
            "prompt_tokens": 0,
            "completion_tokens": 0,
            "total_tokens": 0
        }
    )
