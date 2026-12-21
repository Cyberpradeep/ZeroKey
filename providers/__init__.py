from .base_provider import BaseProvider
from .chatgpt.provider import ChatGPTProvider
from .gemini.provider import GeminiProvider

# Global provider registry
_PROVIDER_FACTORIES = {
    "chatgpt": ChatGPTProvider,
    "gemini": GeminiProvider,
}

_instances = {}


def get_provider(name: str = "chatgpt") -> BaseProvider:
    key = (name or "").strip().lower()
    if key not in _PROVIDER_FACTORIES:
        supported = ", ".join(sorted(_PROVIDER_FACTORIES))
        raise ValueError(f"Unknown provider {name!r}. Supported providers: {supported}")
    if key not in _instances:
        _instances[key] = _PROVIDER_FACTORIES[key]()
    return _instances[key]


__all__ = ["BaseProvider", "ChatGPTProvider", "GeminiProvider", "get_provider"]
