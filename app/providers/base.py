"""Abstract interface for external paper providers."""

from abc import ABC, abstractmethod
from typing import Any


class PaperProvider(ABC):
    """Base class that all paper source plugins must implement."""

    name: str

    @abstractmethod
    def fetch_latest(self, tag: str, limit: int) -> list[dict[str, Any]]:
        """Fetch and normalize the latest papers for a topic.

        Args:
            tag: Provider-specific category or topic identifier.
            limit: Maximum number of papers to return.

        Returns:
            Paper dictionaries using the aggregator's unified schema.
        """
        raise NotImplementedError
