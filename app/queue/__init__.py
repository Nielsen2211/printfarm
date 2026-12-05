"""File library and print queue. See docs/queue-api.md."""
from . import da  # noqa: F401  (Danish texts)
from .routes import create_router

__all__ = ["create_router"]
