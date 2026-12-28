"""Generate a safe .env.example from an existing .env file (`dockenv init`)."""

from __future__ import annotations

import re
from urllib.parse import urlsplit

from dockenv.envfile import Blank, Comment, EnvEntry, EnvFile
from dockenv.secretscan import (
    BOOL_RE,
    NUMBER_RE,
    TOKEN_PATTERNS,
    is_placeholder,
    is_sensitive_key,
    scan_value,
)

SIMPLE_WORD_RE = re.compile(r"[A-Za-z0-9_\-]{1,20}")
COMMENTED_ASSIGNMENT_RE = re.compile(
    r"^(?P<prefix>\s*#\s*)(?P<export>export\s+)?(?P<key>[A-Za-z_][A-Za-z0-9_.\-]*)\s*=(?P<value>.*)$"
)


def render_example(env: EnvFile) -> str:
    """Render `env` as a .env.example, keeping comments and layout but not secrets."""
    lines: list[str] = []
    seen: set[str] = set()
    for node in env.nodes:
        if isinstance(node, Blank):
            lines.append("")
        elif isinstance(node, Comment):
            lines.append(_render_comment(node.text))
        elif isinstance(node, EnvEntry):
            if node.key in seen:
                continue
            seen.add(node.key)
            lines.append(_render_entry(node))
    return "\n".join(lines) + "\n" if lines else ""


def placeholder_for(key: str, value: str) -> str:
    """Decide what value a key should get in .env.example."""
    text = value.strip()
    if not text or "\n" in text or is_sensitive_key(key):
        return ""
    url_hint = _url_hint(text)
    if url_hint is not None:
        return url_hint
    if scan_value(key, text) is not None:
        return ""
    if is_placeholder(text) or BOOL_RE.fullmatch(text) or NUMBER_RE.fullmatch(text):
        return text
    if SIMPLE_WORD_RE.fullmatch(text):
        return text
    return ""


def _render_entry(entry: EnvEntry) -> str:
    prefix = "export " if entry.exported else ""
    line = f"{prefix}{entry.key}={placeholder_for(entry.key, entry.value)}"
    if entry.inline_comment:
        line += f" {entry.inline_comment}"
    return line


def _render_comment(text: str) -> str:
    """Comments may hold commented-out assignments with real values; sanitize those too."""
    match = COMMENTED_ASSIGNMENT_RE.match(text)
    if match:
        value = match.group("value").strip().strip("'\"")
        export = match.group("export") or ""
        key = match.group("key")
        return f"{match.group('prefix')}{export}{key}={placeholder_for(key, value)}"
    for _, pattern in TOKEN_PATTERNS:
        text = pattern.sub("<redacted>", text)
    return text


def _url_hint(value: str) -> str | None:
    """Keep the shape of a URL but none of its identifying parts."""
    try:
        parts = urlsplit(value)
        port = parts.port
    except ValueError:
        return None
    if not parts.scheme or not parts.netloc or "://" not in value:
        return None
    hint = f"{parts.scheme}://"
    if parts.username is not None:
        hint += "<user>"
        if parts.password is not None:
            hint += ":<password>"
        hint += "@"
    hint += "<host>"
    if port is not None:
        hint += f":{port}"
    if parts.path.strip("/"):
        hint += "/<path>"
    return hint
