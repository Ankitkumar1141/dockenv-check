"""Docker Compose parsing: variable interpolation, env_file references and scalar values."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

import yaml
from yaml.nodes import MappingNode, Node, ScalarNode

from dockenv.envfile import split_lines
from dockenv.findings import DockenvError, Finding, Severity

COMPOSE_FILENAMES = ("compose.yaml", "compose.yml", "docker-compose.yaml", "docker-compose.yml")

NAME_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
ASSIGNMENT_RE = re.compile(r"([A-Za-z_][A-Za-z0-9_.\-]*)=(.*)", re.DOTALL)
NULL_TAG = "tag:yaml.org,2002:null"

RefKind = Literal["plain", "default", "required", "alternate", "passthrough"]

# Checked in order, so two-character operators must come before their one-character forms.
_OPERATORS: tuple[tuple[str, RefKind], ...] = (
    (":-", "default"),
    (":?", "required"),
    (":+", "alternate"),
    ("-", "default"),
    ("?", "required"),
    ("+", "alternate"),
)


@dataclass(frozen=True)
class VarRef:
    name: str
    kind: RefKind
    line: int


@dataclass(frozen=True)
class EnvFileRef:
    raw: str
    path: Path
    required: bool
    line: int


@dataclass(frozen=True)
class ScalarValue:
    """A scalar string value, with the mapping key or `KEY=` prefix it belongs to (if any)."""

    key: str | None
    value: str
    line: int


@dataclass
class ComposeFile:
    source: str
    path: Path
    lines: list[str] = field(default_factory=list)
    refs: list[VarRef] = field(default_factory=list)
    env_files: list[EnvFileRef] = field(default_factory=list)
    values: list[ScalarValue] = field(default_factory=list)
    errors: list[Finding] = field(default_factory=list)


class InterpolationError(ValueError):
    pass


def discover_compose_files(directory: Path) -> list[Path]:
    """Find the Compose file (and its override file) the way `docker compose` does."""
    for name in COMPOSE_FILENAMES:
        path = directory / name
        if not path.is_file():
            continue
        stem = name.rsplit(".", 1)[0]
        files = [path]
        for extension in ("yaml", "yml"):
            override = directory / f"{stem}.override.{extension}"
            if override.is_file():
                files.append(override)
                break
        return files
    return []


def find_references(text: str) -> list[tuple[str, RefKind]]:
    """Extract variable references from a Compose string, following the Compose spec.

    Raises InterpolationError on malformed expressions such as `${VAR` or `${}`.
    """
    refs: list[tuple[str, RefKind]] = []
    position = 0
    while position < len(text):
        if text[position] != "$":
            position += 1
            continue
        nxt = text[position + 1 : position + 2]
        if nxt == "$":
            position += 2
        elif nxt == "{":
            position = _parse_braced(text, position, refs)
        else:
            match = NAME_RE.match(text, position + 1)
            if match:
                refs.append((match.group(), "plain"))
                position = match.end()
            else:
                position += 1
    return refs


def _parse_braced(text: str, start: int, refs: list[tuple[str, RefKind]]) -> int:
    position = start + 2
    match = NAME_RE.match(text, position)
    if not match:
        raise InterpolationError(f"Invalid interpolation format: '{_snippet(text, start)}'")
    name = match.group()
    position = match.end()
    if position >= len(text):
        raise InterpolationError(f"Unterminated interpolation: '{_snippet(text, start)}'")
    if text[position] == "}":
        refs.append((name, "plain"))
        return position + 1
    for operator, kind in _OPERATORS:
        if text.startswith(operator, position):
            refs.append((name, kind))
            return _skip_word(text, position + len(operator), start, refs)
    raise InterpolationError(f"Invalid interpolation format: '{_snippet(text, start)}'")


def _skip_word(text: str, position: int, start: int, refs: list[tuple[str, RefKind]]) -> int:
    """Skip the default/error/alternate word, collecting nested references, up to '}'."""
    while position < len(text):
        char = text[position]
        if char == "}":
            return position + 1
        if char == "$":
            nxt = text[position + 1 : position + 2]
            if nxt == "$":
                position += 2
                continue
            if nxt == "{":
                position = _parse_braced(text, position, refs)
                continue
            match = NAME_RE.match(text, position + 1)
            if match:
                refs.append((match.group(), "plain"))
                position = match.end()
                continue
        position += 1
    raise InterpolationError(f"Unterminated interpolation: '{_snippet(text, start)}'")


def _snippet(text: str, start: int) -> str:
    snippet = text[start : start + 40].split("\n", 1)[0]
    return snippet if len(snippet) < 40 else snippet + "..."


def load_compose_file(path: Path, source: str) -> ComposeFile:
    compose = ComposeFile(source, path)
    try:
        text = path.read_bytes().decode("utf-8").removeprefix("\ufeff")
    except OSError as exc:
        raise DockenvError(f"{source}: cannot read file ({exc.strerror or exc})") from exc
    except UnicodeDecodeError as exc:
        compose.errors.append(
            Finding(
                "compose-parse-error",
                Severity.ERROR,
                f"File is not valid UTF-8 (invalid byte at offset {exc.start})",
                source,
            )
        )
        return compose
    compose.lines = split_lines(text)

    loader = getattr(yaml, "CSafeLoader", yaml.SafeLoader)
    try:
        root = yaml.compose(text, Loader=loader)
    except yaml.YAMLError as exc:
        mark = getattr(exc, "problem_mark", None)
        problem = getattr(exc, "problem", None) or str(exc)
        compose.errors.append(
            Finding(
                "compose-parse-error",
                Severity.ERROR,
                f"Invalid YAML: {problem}",
                source,
                mark.line + 1 if mark is not None else None,
            )
        )
        return compose

    if root is None:
        return compose
    if not isinstance(root, yaml.MappingNode):
        compose.errors.append(
            Finding(
                "compose-parse-error",
                Severity.ERROR,
                "Top-level element must be a mapping",
                source,
                root.start_mark.line + 1,
            )
        )
        return compose

    _Walker(compose).walk(root, key=None)
    _collect_service_settings(compose, root)
    return compose


class _Walker:
    """Visit every scalar once, collecting interpolation references and key/value pairs."""

    def __init__(self, compose: ComposeFile) -> None:
        self.compose = compose
        self.visited: set[int] = set()

    def walk(self, node: Node, key: str | None) -> None:
        if id(node) in self.visited:
            return
        self.visited.add(id(node))
        if isinstance(node, yaml.ScalarNode):
            self._scalar(node, key)
        elif isinstance(node, yaml.SequenceNode):
            for item in node.value:
                self.walk(item, None)
        elif isinstance(node, yaml.MappingNode):
            for key_node, value_node in node.value:
                child_key = key_node.value if isinstance(key_node, yaml.ScalarNode) else None
                self.walk(value_node, None if child_key == "<<" else child_key)

    def _scalar(self, node: ScalarNode, key: str | None) -> None:
        if node.tag == NULL_TAG:
            return
        value: str = node.value
        if key is None:
            assignment = ASSIGNMENT_RE.fullmatch(value)
            if assignment:
                key, value = assignment.group(1), assignment.group(2)
        line = node.start_mark.line + 1
        self.compose.values.append(ScalarValue(key, value, line))

        if "$" not in node.value:
            return
        try:
            refs = find_references(node.value)
        except InterpolationError as exc:
            self.compose.errors.append(
                Finding(
                    "compose-invalid-interpolation",
                    Severity.ERROR,
                    str(exc),
                    self.compose.source,
                    line,
                )
            )
            return
        for name, kind in refs:
            self.compose.refs.append(VarRef(name, kind, _ref_line(node, name)))


def _ref_line(node: ScalarNode, name: str) -> int:
    """Best-effort source line of a reference inside a (possibly multi-line) scalar."""
    start = node.start_mark.line + 1
    if node.style == "|":
        offset = node.value.find(name)
        return start + 1 + node.value.count("\n", 0, max(offset, 0))
    if node.style == ">":
        return start + 1
    return start


def _collect_service_settings(compose: ComposeFile, root: MappingNode) -> None:
    services = _mapping_get(root, "services")
    if not isinstance(services, yaml.MappingNode):
        return
    base_dir = compose.path.parent
    for _, service in services.value:
        if not isinstance(service, yaml.MappingNode):
            continue
        env_file = _mapping_get(service, "env_file")
        if env_file is not None:
            compose.env_files.extend(_env_file_refs(env_file, base_dir))
        environment = _mapping_get(service, "environment")
        if environment is not None:
            compose.refs.extend(_passthrough_refs(environment))


def _env_file_refs(node: Node, base_dir: Path) -> list[EnvFileRef]:
    items = node.value if isinstance(node, yaml.SequenceNode) else [node]
    refs: list[EnvFileRef] = []
    for item in items:
        required = True
        path_node: Node | None = item
        if isinstance(item, yaml.MappingNode):
            path_node = _mapping_get(item, "path")
            required_node = _mapping_get(item, "required")
            if isinstance(required_node, yaml.ScalarNode):
                required = required_node.value.lower() != "false"
        if not isinstance(path_node, yaml.ScalarNode) or path_node.tag == NULL_TAG:
            continue
        raw = path_node.value
        refs.append(EnvFileRef(raw, base_dir / raw, required, path_node.start_mark.line + 1))
    return refs


def _passthrough_refs(node: Node) -> list[VarRef]:
    """`environment: [DEBUG]` or `environment: {DEBUG: }` reads DEBUG from the environment."""
    refs: list[VarRef] = []
    if isinstance(node, yaml.SequenceNode):
        for item in node.value:
            if isinstance(item, yaml.ScalarNode) and NAME_RE.fullmatch(item.value):
                refs.append(VarRef(item.value, "passthrough", item.start_mark.line + 1))
    elif isinstance(node, yaml.MappingNode):
        for key_node, value_node in node.value:
            if (
                isinstance(key_node, yaml.ScalarNode)
                and isinstance(value_node, yaml.ScalarNode)
                and value_node.tag == NULL_TAG
                and NAME_RE.fullmatch(key_node.value)
            ):
                refs.append(VarRef(key_node.value, "passthrough", key_node.start_mark.line + 1))
    return refs


def _mapping_get(node: Node, key: str) -> Node | None:
    """Look up `key` in a mapping node, following YAML merge keys (`<<`)."""
    if not isinstance(node, yaml.MappingNode):
        return None
    merged: list[Node] = []
    for key_node, value_node in node.value:
        if not isinstance(key_node, yaml.ScalarNode):
            continue
        if key_node.value == key:
            return value_node
        if key_node.value == "<<":
            merged.extend(
                value_node.value if isinstance(value_node, yaml.SequenceNode) else [value_node]
            )
    for source in merged:
        found = _mapping_get(source, key)
        if found is not None:
            return found
    return None
