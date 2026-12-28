from __future__ import annotations

import io
import json

import pytest

from dockenv.checks import CheckResult
from dockenv.findings import Finding, Severity
from dockenv.report import render_json, render_text, should_use_color


def sample() -> CheckResult:
    return CheckResult(
        findings=[
            Finding("missing-key", Severity.ERROR, "'A' is missing", ".env", key="A"),
            Finding("extra-key", Severity.WARNING, "'B' is extra", ".env", 3, "B"),
        ],
        notes=["something was skipped"],
        env=".env",
        example=".env.example",
        compose=["compose.yaml"],
    )


def test_text_output_without_color() -> None:
    output = render_text(sample(), strict=False, color=False)
    assert output.splitlines() == [
        ".env: error [missing-key] 'A' is missing",
        ".env:3: warning [extra-key] 'B' is extra",
        "",
        "note: something was skipped",
        "Checked .env, .env.example, compose.yaml",
        "Found 1 error and 1 warning.",
    ]
    assert "\033[" not in output


def test_text_output_with_color() -> None:
    output = render_text(sample(), strict=False, color=True)
    assert "\033[31m" in output
    assert "\033[33m" in output


def test_strict_summary() -> None:
    output = render_text(sample(), strict=True, color=False)
    assert output.endswith("Warnings are treated as errors (--strict).")


def test_clean_summary() -> None:
    result = CheckResult(example=".env.example")
    assert render_text(result, strict=False, color=False).splitlines() == [
        "Checked .env.example",
        "No problems found.",
    ]


def test_json_output() -> None:
    payload = json.loads(render_json(sample(), exit_code=1))
    assert payload["schema_version"] == 1
    assert payload["files"] == {
        "env": ".env",
        "example": ".env.example",
        "compose": ["compose.yaml"],
    }
    assert payload["summary"] == {"errors": 1, "warnings": 1, "exit_code": 1}
    assert payload["notes"] == ["something was skipped"]
    assert payload["findings"][1] == {
        "rule": "extra-key",
        "severity": "warning",
        "path": ".env",
        "line": 3,
        "key": "B",
        "message": "'B' is extra",
    }


class FakeTTY(io.StringIO):
    def isatty(self) -> bool:
        return True


def test_color_detection(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("NO_COLOR", raising=False)
    monkeypatch.setattr("dockenv.report.os.name", "posix")
    assert should_use_color(False, FakeTTY())
    assert not should_use_color(True, FakeTTY())
    assert not should_use_color(False, io.StringIO())
    monkeypatch.setenv("NO_COLOR", "1")
    assert not should_use_color(False, FakeTTY())
