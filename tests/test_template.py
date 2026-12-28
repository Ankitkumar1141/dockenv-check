from __future__ import annotations

import textwrap

import pytest

from dockenv.envfile import parse_env_text
from dockenv.template import placeholder_for, render_example

from .fakes import FAKE_STRIPE_KEY


def render(text: str) -> str:
    return render_example(parse_env_text(textwrap.dedent(text).lstrip("\n"), ".env"))


def test_preserves_layout_and_strips_secrets() -> None:
    source = f"""
    # App settings
    DEBUG=true
    PORT=8000
    LOG_LEVEL=info

    # Database
    export DATABASE_URL=postgres://app:s3cr3t@prod-db.internal:5432/app
    DB_PASSWORD="hunter2"  # rotate monthly

    # Third parties
    STRIPE_KEY={FAKE_STRIPE_KEY}
    SENTRY_DSN= # optional
    COMPANY_NAME=Acme Corporation Holdings
    """
    expected = """
    # App settings
    DEBUG=true
    PORT=8000
    LOG_LEVEL=info

    # Database
    export DATABASE_URL=postgres://<user>:<password>@<host>:5432/<path>
    DB_PASSWORD= # rotate monthly

    # Third parties
    STRIPE_KEY=
    SENTRY_DSN= # optional
    COMPANY_NAME=
    """
    assert render(source) == textwrap.dedent(expected).lstrip("\n")


@pytest.mark.parametrize(
    ("key", "value", "expected"),
    [
        ("DEBUG", "False", "False"),
        ("WORKERS", "4", "4"),
        ("RATIO", "0.5", "0.5"),
        ("APP_ENV", "production", "production"),
        ("BASE", "${OTHER_VAR}", "${OTHER_VAR}"),
        ("HOST", "<db-host>", "<db-host>"),
        ("REDIS_URL", "redis://cache:6379/0", "redis://<host>:6379/<path>"),
        ("API_URL", "https://api.example.com", "https://<host>"),
        ("SMTP_HOST", "smtp.mailprovider.net", ""),
        ("API_TOKEN", "short", ""),
        ("JWT_SECRET", "anything", ""),
        ("GREETING", "hello world", ""),
        ("CERT", "line1\nline2", ""),
        ("EMPTY", "", ""),
    ],
)
def test_placeholder_rules(key: str, value: str, expected: str) -> None:
    assert placeholder_for(key, value) == expected


def test_commented_out_assignments_are_sanitized() -> None:
    output = render(
        f"""
        # STRIPE_KEY={FAKE_STRIPE_KEY}
        #DB_PASSWORD='old-password'
        # A plain comment about {FAKE_STRIPE_KEY}
        A=1
        """
    )
    assert FAKE_STRIPE_KEY not in output
    assert output.splitlines() == [
        "# STRIPE_KEY=",
        "#DB_PASSWORD=",
        "# A plain comment about <redacted>",
        "A=1",
    ]


def test_duplicate_keys_are_emitted_once() -> None:
    assert render("A=1\nA=2\n") == "A=1\n"


def test_empty_input() -> None:
    assert render("") == ""


def test_generated_example_passes_its_own_secret_scan() -> None:
    from dockenv.checks import scan_env_secrets

    output = render(f"DB_PASSWORD=hunter2\nKEY_ID={FAKE_STRIPE_KEY}\nURL=postgres://u:p@h/db\n")
    assert scan_env_secrets(parse_env_text(output, ".env.example")) == []
