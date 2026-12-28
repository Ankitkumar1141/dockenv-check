from __future__ import annotations

from pathlib import Path

import pytest

from dockenv.compose import (
    InterpolationError,
    discover_compose_files,
    find_references,
    load_compose_file,
)

from .conftest import Project


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("$VAR", [("VAR", "plain")]),
        ("${VAR}", [("VAR", "plain")]),
        ("prefix-${VAR}-suffix", [("VAR", "plain")]),
        ("${VAR:-default}", [("VAR", "default")]),
        ("${VAR-default}", [("VAR", "default")]),
        ("${VAR:?must be set}", [("VAR", "required")]),
        ("${VAR?must be set}", [("VAR", "required")]),
        ("${VAR:+alternate}", [("VAR", "alternate")]),
        ("${VAR+alternate}", [("VAR", "alternate")]),
        ("${VAR:-}", [("VAR", "default")]),
        ("$$VAR", []),
        ("$${VAR}", []),
        ("price: 5$", []),
        ("$ 5", []),
        ("${A:-${B}}", [("A", "default"), ("B", "plain")]),
        ("${A:-${B:-${C}}}", [("A", "default"), ("B", "default"), ("C", "plain")]),
        ("${A:-$B}", [("A", "default"), ("B", "plain")]),
        ("${A:-$$literal}", [("A", "default")]),
        ("$A$B", [("A", "plain"), ("B", "plain")]),
        ("${HOST}:${PORT:-5432}", [("HOST", "plain"), ("PORT", "default")]),
    ],
)
def test_find_references(text: str, expected: list[tuple[str, str]]) -> None:
    assert find_references(text) == expected


@pytest.mark.parametrize("text", ["${VAR", "${}", "${1VAR}", "${VAR:-unterminated", "${VAR!}"])
def test_invalid_interpolation(text: str) -> None:
    with pytest.raises(InterpolationError):
        find_references(text)


def test_discover_prefers_compose_yaml_and_finds_override(project: Project) -> None:
    project.write("docker-compose.yml", "services: {}\n")
    project.write("compose.yaml", "services: {}\n")
    project.write("compose.override.yml", "services: {}\n")
    assert [p.name for p in discover_compose_files(project.root)] == [
        "compose.yaml",
        "compose.override.yml",
    ]


def test_discover_returns_empty_when_missing(tmp_path: Path) -> None:
    assert discover_compose_files(tmp_path) == []


def test_references_have_line_numbers(project: Project) -> None:
    path = project.write(
        "compose.yaml",
        """
        services:
          web:
            image: "app:${TAG:-latest}"
            environment:
              DATABASE_URL: ${DATABASE_URL}
        """,
    )
    compose = load_compose_file(path, "compose.yaml")
    assert compose.errors == []
    assert [(r.name, r.kind, r.line) for r in compose.refs] == [
        ("TAG", "default", 3),
        ("DATABASE_URL", "plain", 5),
    ]


def test_block_scalar_reference_line(project: Project) -> None:
    path = project.write(
        "compose.yaml",
        """
        services:
          job:
            command: |
              echo start
              echo ${GREETING}
        """,
    )
    (ref,) = load_compose_file(path, "compose.yaml").refs
    assert (ref.name, ref.line) == ("GREETING", 5)


def test_anchors_and_merge_keys_are_followed_once(project: Project) -> None:
    path = project.write(
        "compose.yaml",
        """
        x-common: &common
          env_file: common.env
          environment:
            LOG_LEVEL: ${LOG_LEVEL}
        services:
          api:
            <<: *common
            image: api
          worker:
            <<: *common
            image: worker
        """,
    )
    compose = load_compose_file(path, "compose.yaml")
    assert [r.name for r in compose.refs] == ["LOG_LEVEL"]
    assert [ref.raw for ref in compose.env_files] == ["common.env", "common.env"]


def test_env_file_syntaxes(project: Project) -> None:
    path = project.write(
        "compose.yaml",
        """
        services:
          a:
            env_file: a.env
          b:
            env_file:
              - b1.env
              - path: b2.env
                required: false
              - path: ./config/b3.env
                required: true
        """,
    )
    refs = load_compose_file(path, "compose.yaml").env_files
    assert [(r.raw, r.required, r.line) for r in refs] == [
        ("a.env", True, 3),
        ("b1.env", True, 6),
        ("b2.env", False, 7),
        ("./config/b3.env", True, 9),
    ]
    assert refs[0].path == project.root / "a.env"


def test_passthrough_environment_entries(project: Project) -> None:
    path = project.write(
        "compose.yaml",
        """
        services:
          a:
            environment:
              - DEBUG
              - MODE=prod
          b:
            environment:
              TZ:
              LANG: en_US
        """,
    )
    refs = load_compose_file(path, "compose.yaml").refs
    assert [(r.name, r.kind, r.line) for r in refs] == [
        ("DEBUG", "passthrough", 4),
        ("TZ", "passthrough", 8),
    ]


def test_key_value_pairs_are_collected_for_secret_scanning(project: Project) -> None:
    path = project.write(
        "compose.yaml",
        """
        services:
          db:
            environment:
              - POSTGRES_PASSWORD=hunter2
            labels:
              owner: team
        """,
    )
    values = {(v.key, v.value, v.line) for v in load_compose_file(path, "compose.yaml").values}
    assert ("POSTGRES_PASSWORD", "hunter2", 4) in values
    assert ("owner", "team", 6) in values


def test_invalid_interpolation_is_reported_with_line(project: Project) -> None:
    path = project.write("compose.yaml", "services:\n  web:\n    image: app:${TAG\n")
    (error,) = load_compose_file(path, "compose.yaml").errors
    assert (error.rule, error.line) == ("compose-invalid-interpolation", 3)


def test_invalid_yaml_is_reported_with_line(project: Project) -> None:
    path = project.write("compose.yaml", "services:\n  web:\n    image: [unclosed\n")
    (error,) = load_compose_file(path, "compose.yaml").errors
    assert error.rule == "compose-parse-error"
    assert error.line is not None


@pytest.mark.parametrize("content", ["", "# only a comment\n"])
def test_empty_compose_file_is_fine(project: Project, content: str) -> None:
    path = project.write("compose.yaml", content)
    compose = load_compose_file(path, "compose.yaml")
    assert compose.errors == []
    assert compose.refs == []


def test_non_mapping_root_is_an_error(project: Project) -> None:
    path = project.write("compose.yaml", "- just\n- a list\n")
    (error,) = load_compose_file(path, "compose.yaml").errors
    assert error.message == "Top-level element must be a mapping"


def test_yaml_booleans_are_read_as_raw_text(project: Project) -> None:
    path = project.write("compose.yaml", "x-flags:\n  enabled: yes\n  port: 0800\n")
    values = {(v.key, v.value) for v in load_compose_file(path, "compose.yaml").values}
    assert ("enabled", "yes") in values
    assert ("port", "0800") in values
