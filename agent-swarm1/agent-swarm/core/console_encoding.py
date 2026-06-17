"""
Console encoding helpers.

Transport data stays UTF-8; this only makes terminal output safer on Windows.
"""

import locale
import os
import sys


def configure_console_encoding():
    """Prefer UTF-8 console output without changing HTTP/MCP payloads."""
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")


def get_encoding_diagnostics() -> dict:
    """Return non-secret runtime encoding diagnostics for startup logs."""
    return {
        "stdout": getattr(sys.stdout, "encoding", None),
        "stderr": getattr(sys.stderr, "encoding", None),
        "preferred": locale.getpreferredencoding(False),
        "PYTHONIOENCODING": os.getenv("PYTHONIOENCODING"),
        "PYTHONUTF8": os.getenv("PYTHONUTF8"),
    }
