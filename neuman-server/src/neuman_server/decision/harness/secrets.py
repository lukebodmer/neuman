"""Recognise credentials a user pasted into a message.

This is a warning, not a redaction. The event log is the record of what was
said, and silently changing a user's message would break both the record and
the next turn that needs the value. What it does instead is name the shapes so
the model can tell the person the credential is now in the transcript and
should be rotated if it is live.

The patterns are deliberately specific. A password-looking assignment or a
private-key block is worth a warning; a word containing "token" is not, and a
detector that fires on prose teaches people to ignore it.
"""

from __future__ import annotations

import re

__all__ = ["find_secrets"]

_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("cloudflare token", re.compile(r"\bcfut_[A-Za-z0-9_-]{20,}")),
    ("github token", re.compile(r"\b(?:ghp_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{20,})")),
    ("api key", re.compile(r"\bsk-[A-Za-z0-9_-]{20,}")),
    ("aws access key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("private key", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
    (
        "password or passphrase",
        re.compile(r"(?i)\b(?:password|passwd|passphrase)\s*[:=]\s*\S{8,}"),
    ),
    ("slack token", re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{10,}")),
)


def find_secrets(text: str) -> list[str]:
    """The names of credential shapes in `text`, in a stable order.

    Names only, never the value: the caller logs the kind, and a log that
    quoted the match would be the same leak it is warning about.
    """

    return [name for name, pattern in _PATTERNS if pattern.search(text)]
