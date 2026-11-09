"""Provider plugin initialization and lookup helpers."""

from app.providers.arxiv import ArxivProvider
from app.providers.base import PaperProvider
from app.providers.registry import REGISTRY, register

# Add a provider by creating its module and adding one registration line here.
register(ArxivProvider())


def get_provider(name: str = "arxiv") -> PaperProvider:
    """Return a registered provider by name.

    Args:
        name: The registered provider identifier.

    Returns:
        The requested provider implementation.

    Raises:
        KeyError: If no provider is registered under the requested name.
    """
    return REGISTRY[name]
