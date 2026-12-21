"""
Core utilities package.
Uses lazy attribute imports so pure-Python modules (e.g. prompt_compiler)
can be imported without requiring Playwright to be installed.
"""

__all__ = ["BrowserManager", "FileUploader"]


def __getattr__(name: str):
    if name == "BrowserManager":
        from .browser_manager import BrowserManager
        return BrowserManager
    if name == "FileUploader":
        from .file_uploader import FileUploader
        return FileUploader
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
