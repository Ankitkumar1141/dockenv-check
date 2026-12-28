"""Audit .env, .env.example and Docker Compose files before deployment."""

from importlib.metadata import PackageNotFoundError, version

try:
    __version__ = version("dockenv-check")
except PackageNotFoundError:  # pragma: no cover - only when running from a raw checkout
    __version__ = "0+unknown"

__all__ = ["__version__"]
