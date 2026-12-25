"""InternalKnowledgeHub backend package."""

from flask import Flask

__version__ = "1.0.0"
__all__ = ["create_app"]


def create_app(config_name: str | None = None) -> Flask:
    """Load the API factory only when a caller requests an application."""
    from app.main import create_app as create_flask_app

    return create_flask_app(config_name)
