"""Human-readable and JSON renderers for check results."""

from __future__ import annotations

import json
import os
from typing import TextIO

from dockenv.checks import CheckResult
from dockenv.findings import Finding, Severity

JSON_SCHEMA_VERSION = 1

_RESET = "\033[0m"
_BOLD = "\033[1m"
_DIM = "\033[2m"
_RED = "\033[31m"
_YELLOW = "\033[33m"
_GREEN = "\033[32m"


class Style:
    def __init__(self, enabled: bool) -> None:
        self.enabled = enabled

    def __call__(self, text: str, *codes: str) -> str:
        if not self.enabled or not codes:
            return text
        return "".join(codes) + text + _RESET


def should_use_color(no_color: bool, stream: TextIO) -> bool:
    """Honor --no-color, the NO_COLOR convention (https://no-color.org) and non-TTY output."""
    if no_color or os.environ.get("NO_COLOR"):
        return False
    isatty = getattr(stream, "isatty", None)
    if isatty is None or not isatty():
        return False
    if os.name == "nt":
        return _enable_windows_ansi()
    return True


def _enable_windows_ansi() -> bool:
    try:
        import ctypes

        kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
        handle = kernel32.GetStdHandle(-11)  # STD_OUTPUT_HANDLE
        mode = ctypes.c_uint32()
        if not kernel32.GetConsoleMode(handle, ctypes.byref(mode)):
            return False
        return bool(kernel32.SetConsoleMode(handle, mode.value | 0x0004))
    except (AttributeError, OSError):
        return False


def format_finding(finding: Finding, style: Style) -> str:
    location = finding.path or "<unknown>"
    if finding.line is not None:
        location += f":{finding.line}"
    if finding.severity is Severity.ERROR:
        severity = style("error", _BOLD, _RED)
    else:
        severity = style("warning", _BOLD, _YELLOW)
    rule = style(f"[{finding.rule}]", _DIM)
    return f"{style(location + ':', _BOLD)} {severity} {rule} {finding.message}"


def render_text(result: CheckResult, *, strict: bool, color: bool) -> str:
    style = Style(color)
    lines = [format_finding(finding, style) for finding in result.findings]
    if lines:
        lines.append("")
    lines.extend(style(f"note: {note}", _DIM) for note in result.notes)
    if result.checked_files:
        lines.append(f"Checked {', '.join(result.checked_files)}")

    if not result.findings:
        lines.append(style("No problems found.", _GREEN))
    else:
        summary = (
            f"Found {_plural(result.errors, 'error')} and {_plural(result.warnings, 'warning')}."
        )
        if strict and result.warnings:
            summary += " Warnings are treated as errors (--strict)."
        failed = result.errors > 0 or (strict and result.warnings > 0)
        lines.append(style(summary, _BOLD, _RED if failed else _YELLOW))
    return "\n".join(lines)


def render_json(result: CheckResult, *, exit_code: int) -> str:
    payload = {
        "schema_version": JSON_SCHEMA_VERSION,
        "files": {"env": result.env, "example": result.example, "compose": result.compose},
        "summary": {
            "errors": result.errors,
            "warnings": result.warnings,
            "exit_code": exit_code,
        },
        "notes": result.notes,
        "findings": [
            {
                "rule": finding.rule,
                "severity": finding.severity.value,
                "path": finding.path,
                "line": finding.line,
                "key": finding.key,
                "message": finding.message,
            }
            for finding in result.findings
        ],
    }
    return json.dumps(payload, indent=2)


def _plural(count: int, word: str) -> str:
    return f"{count} {word}" if count == 1 else f"{count} {word}s"
