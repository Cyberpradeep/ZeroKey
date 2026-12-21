"""
Structured Logging Architecture for ZeroKey using structlog.
Provides unified, high-performance structured logging for console and rotating file output.
"""

import sys
import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Optional
import structlog
from config.settings import settings

_LOGGING_CONFIGURED = False

def setup_logging(
    log_level: Optional[str] = None,
    log_file: Optional[str] = None,
    enable_file_logging: bool = True
) -> None:
    """
    Configures structlog and standard library logging handlers.
    Outputs readable logs to stdout and rotating structured JSON records to logs/zerokey.log.
    """
    global _LOGGING_CONFIGURED
    if _LOGGING_CONFIGURED:
        return

    level_name = (log_level or settings.LOG_LEVEL or "INFO").upper()
    numeric_level = getattr(logging, level_name, logging.INFO)

    # Common structlog processor chain
    shared_processors = [
        structlog.contextvars.merge_contextvars,
        structlog.stdlib.add_logger_name,
        structlog.stdlib.add_log_level,
        structlog.stdlib.PositionalArgumentsFormatter(),
        structlog.processors.TimeStamper(fmt="%Y-%m-%d %H:%M:%S", utc=False),
        structlog.processors.StackInfoRenderer(),
        structlog.processors.format_exc_info,
        structlog.processors.UnicodeDecoder(),
    ]

    structlog.configure(
        processors=shared_processors + [
            structlog.stdlib.ProcessorFormatter.wrap_for_formatter,
        ],
        logger_factory=structlog.stdlib.LoggerFactory(),
        wrapper_class=structlog.stdlib.BoundLogger,
        cache_logger_on_first_use=True,
    )

    handlers = []

    # 1. Console Handler (Colored when supported, clean plain text otherwise)
    use_colors = sys.stdout.isatty()
    if use_colors and sys.platform == "win32":
        try:
            import colorama  # noqa: F401
        except ImportError:
            use_colors = False

    console_handler = logging.StreamHandler(sys.stdout)
    console_formatter = structlog.stdlib.ProcessorFormatter(
        foreign_pre_chain=shared_processors,
        processor=structlog.dev.ConsoleRenderer(colors=use_colors, pad_event_to=30)
    )
    console_handler.setFormatter(console_formatter)
    console_handler.setLevel(numeric_level)
    handlers.append(console_handler)

    # 2. Rotating File Handler (Persistent JSON log lines with bounded disk usage)
    if enable_file_logging:
        logs_dir = Path(settings.LOGS_DIR)
        target_file = Path(log_file) if log_file else (logs_dir / "zerokey.log")
        try:
            target_file.parent.mkdir(parents=True, exist_ok=True)
            file_handler = RotatingFileHandler(
                str(target_file),
                maxBytes=10_000_000,
                backupCount=5,
                encoding="utf-8"
            )
            file_formatter = structlog.stdlib.ProcessorFormatter(
                foreign_pre_chain=shared_processors,
                processor=structlog.processors.JSONRenderer()
            )
            file_handler.setFormatter(file_formatter)
            file_handler.setLevel(numeric_level)
            handlers.append(file_handler)
        except Exception as e:
            sys.stderr.write(f"[Warning] Failed to initialize file logger at {target_file}: {e}\n")

    # Intercept standard library logging
    root_logger = logging.getLogger()
    root_logger.setLevel(numeric_level)
    root_logger.handlers = handlers

    # Quiet overly chatty third-party loggers
    logging.getLogger("uvicorn.access").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)
    logging.getLogger("httpx").setLevel(logging.WARNING)

    _LOGGING_CONFIGURED = True


def get_logger(name: str = "zerokey"):
    """
    Returns a structlog bound logger configured with the given module name.
    Logging is initialized lazily on first logger lookup rather than on module import.
    """
    if not _LOGGING_CONFIGURED:
        setup_logging()
    return structlog.get_logger(name)
