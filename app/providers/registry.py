"""Registry for provider plugins."""

from app.providers.base import PaperProvider

REGISTRY: dict[str, PaperProvider] = {}


def register(provider: PaperProvider) -> None:
    """Register a paper provider by its unique name.

    Args:
        provider: A provider implementation to add to the registry.

    Returns:
        None.

    Raises:
        ValueError: If another provider is already registered under that name.
    """
    if provider.name in REGISTRY and REGISTRY[provider.name] is not provider:
        raise ValueError(f"A provider named {provider.name!r} is already registered.")
    REGISTRY[provider.name] = provider
