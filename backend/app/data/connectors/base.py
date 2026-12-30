from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any

from app.core.enums import EtlDataDomain


@dataclass(slots=True)
class ConnectorBatch:
    connector_name: str
    data_domain: EtlDataDomain
    source_file: str | None
    records: list[dict[str, Any]] = field(default_factory=list)


class BaseDataConnector(ABC):
    """Unified ingestion contract for all external and file-based data sources."""

    name: str = "base"

    @abstractmethod
    def fetch(self, data_domain: EtlDataDomain, **kwargs: Any) -> ConnectorBatch:
        """Read raw records for a given data domain and return a standardized batch."""
