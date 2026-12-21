"""
File and image attachment handler for ChatGPT.
Handles validated local file paths (when explicitly opted in), base64 vision images,
MIME extension sanitization, upload completion detection, and temp file cleanup.
"""

import os
import re
import base64
import asyncio
from pathlib import Path
from typing import List, Optional, Tuple
from playwright.async_api import Page
from config.settings import settings
from config import selectors
from config.logger import get_logger

logger = get_logger("file_uploader")

MIME_EXTENSION_MAP = {
    "image/png": "png",
    "image/jpeg": "jpg",
    "image/jpg": "jpg",
    "image/webp": "webp",
    "image/gif": "gif",
    "image/svg+xml": "svg",
    "application/pdf": "pdf",
    "text/plain": "txt",
    "text/csv": "csv",
    "text/markdown": "md",
    "application/json": "json",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": "docx",
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": "xlsx",
}

SAFE_EXT_RE = re.compile(r"^[a-z0-9]{1,10}$")


def sanitize_mime_extension(mime: str) -> str:
    """Maps a MIME type to a safe, lowercase file extension without path characters."""
    mime_clean = (mime or "").strip().lower()
    if mime_clean in MIME_EXTENSION_MAP:
        return MIME_EXTENSION_MAP[mime_clean]
    if "/" in mime_clean:
        candidate = mime_clean.split("/", 1)[1].split("+", 1)[0].strip()
        if candidate == "jpeg":
            return "jpg"
        if SAFE_EXT_RE.match(candidate):
            return candidate
    raise ValueError(f"Unsupported or invalid MIME type for upload: {mime!r}")


class FileUploader:
    def __init__(
        self,
        temp_dir: str = settings.TEMP_UPLOADS_DIR,
        allow_local_paths: Optional[bool] = None,
        allowed_dirs: Optional[List[str]] = None,
    ):
        self.temp_dir = temp_dir
        self.allow_local_paths = (
            settings.ALLOW_LOCAL_FILE_PATHS if allow_local_paths is None else allow_local_paths
        )
        self.allowed_dirs = allowed_dirs if allowed_dirs is not None else settings.ALLOWED_UPLOAD_DIRS
        os.makedirs(self.temp_dir, exist_ok=True)

    def _is_within_allowed_dirs(self, target: Path) -> bool:
        roots = self.allowed_dirs if self.allowed_dirs else [self.temp_dir]
        resolved_target = target.resolve()
        for root in roots:
            try:
                resolved_root = Path(root).resolve()
                if resolved_target == resolved_root or resolved_root in resolved_target.parents:
                    return True
            except Exception:
                continue
        return False

    def prepare_file(self, file_source: str) -> Tuple[str, bool]:
        """
        Validates a file source and returns (resolved_path, is_temp_file).
        - Base64 data URLs are decoded into temp_dir and marked for cleanup.
        - Remote HTTP/HTTPS URLs are rejected with a clear ValueError.
        - Local filesystem paths are rejected unless ALLOW_LOCAL_FILE_PATHS=true
          and the resolved path lies inside ALLOWED_UPLOAD_DIRS (or temp_dir).
        """
        if not isinstance(file_source, str) or not file_source.strip():
            raise ValueError("File source must be a non-empty string.")

        source = file_source.strip()

        # Case 1: Base64 Data URL (e.g. data:image/png;base64,iVBORw0KGgo...)
        if source.startswith("data:") and ";base64," in source:
            header, data = source.split(";base64,", 1)
            match = re.search(r"data:([^;]+)", header)
            mime = match.group(1) if match else "image/png"
            ext = sanitize_mime_extension(mime)

            os.makedirs(self.temp_dir, exist_ok=True)
            temp_filename = f"upload_{os.urandom(8).hex()}.{ext}"
            temp_path = os.path.join(self.temp_dir, temp_filename)
            decoded = base64.b64decode(data, validate=True)
            with open(temp_path, "wb") as f:
                f.write(decoded)
            logger.info("Saved base64 upload to temporary file", path=temp_path, bytes=len(decoded))
            return temp_path, True

        # Case 2: Remote URLs are not fetched automatically
        if source.lower().startswith(("http://", "https://")):
            raise ValueError(
                "Remote HTTP/HTTPS image URLs are not supported. Provide a base64 data URL instead."
            )

        # Case 3: Local filesystem path (blocked unless explicitly enabled and inside allowed dirs)
        if not self.allow_local_paths:
            raise PermissionError(
                "Local filesystem path uploads are disabled for security. "
                "Send a base64 data URL or set ALLOW_LOCAL_FILE_PATHS=true with ALLOWED_UPLOAD_DIRS."
            )

        candidate_path = Path(source)
        if not candidate_path.exists() or not candidate_path.is_file():
            raise FileNotFoundError(f"File not found: {source}")

        resolved_path = candidate_path.resolve()
        if not self._is_within_allowed_dirs(resolved_path):
            raise PermissionError(
                f"Local file path is outside allowed upload directories: {source}"
            )

        return str(resolved_path), False

    def cleanup_temp_files(self, temp_paths: List[str]) -> None:
        """Removes decoded temporary upload files."""
        for path in temp_paths:
            try:
                if path and os.path.exists(path):
                    os.remove(path)
                    logger.info("Cleaned up temporary upload file", path=path)
            except Exception as e:
                logger.warning("Failed to remove temporary upload file", path=path, error=str(e))

    async def attach_files(self, page: Page, files: List[str]) -> List[str]:
        """
        Attaches files to the ChatGPT prompt box using the hidden file input,
        waits for upload progress to complete, and returns the list of temporary
        files created so the caller can clean them up after submission.
        """
        if not files:
            return []

        resolved_paths: List[str] = []
        temp_paths: List[str] = []
        try:
            for f in files:
                path, is_temp = self.prepare_file(f)
                resolved_paths.append(path)
                if is_temp:
                    temp_paths.append(path)

            logger.info("Attaching file(s) to prompt", count=len(resolved_paths))
            file_input = page.locator(selectors.FILE_INPUT).first
            await file_input.set_input_files(resolved_paths)
            await asyncio.sleep(1.0)

            # Wait for file upload loading indicators to disappear (up to 30s)
            logger.info("Waiting for file uploads to complete...")
            for _ in range(60):
                is_loading = False
                for sel in selectors.FILE_LOADING_INDICATOR:
                    try:
                        if await page.locator(sel).first.is_visible(timeout=300):
                            is_loading = True
                            break
                    except Exception:
                        pass
                if not is_loading:
                    break
                await asyncio.sleep(0.5)

            logger.info("File upload attachment complete.")
            return temp_paths
        except Exception:
            self.cleanup_temp_files(temp_paths)
            raise
