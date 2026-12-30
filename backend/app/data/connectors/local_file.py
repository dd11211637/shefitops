import csv
import json
from pathlib import Path
from typing import Any

from app.core.enums import EtlDataDomain
from app.data.connectors.base import BaseDataConnector, ConnectorBatch


class LocalFileConnector(BaseDataConnector):
    """Read CSV, JSON, or JSONL files from local disk into a standardized ConnectorBatch."""

    name = "local_file"

    def fetch(
        self,
        data_domain: EtlDataDomain,
        *,
        file_path: str | Path,
        **kwargs: Any,
    ) -> ConnectorBatch:
        path = Path(file_path)
        if not path.exists() or not path.is_file():
            raise FileNotFoundError(f"Data source file not found: {path}")

        suffix = path.suffix.lower()
        if suffix == ".csv":
            records = self._read_csv(path)
        elif suffix == ".json":
            records = self._read_json(path)
        elif suffix == ".jsonl":
            records = self._read_jsonl(path)
        else:
            raise ValueError(f"Unsupported file format '{suffix}'. Expected .csv, .json, or .jsonl")

        return ConnectorBatch(
            connector_name=self.name,
            data_domain=data_domain,
            source_file=str(path),
            records=records,
        )

    @staticmethod
    def _read_csv(path: Path) -> list[dict[str, Any]]:
        # Use errors='replace' so invalid UTF-8 becomes U+FFFD for ETL quarantine.
        with path.open("r", encoding="utf-8-sig", errors="replace", newline="") as fh:
            reader = csv.DictReader(fh)
            return [dict(row) for row in reader]

    @staticmethod
    def _read_json(path: Path) -> list[dict[str, Any]]:
        raw = path.read_text(encoding="utf-8-sig", errors="replace")
        parsed = json.loads(raw)
        if isinstance(parsed, list):
            return [dict(item) for item in parsed if isinstance(item, dict)]
        if isinstance(parsed, dict) and isinstance(parsed.get("records"), list):
            return [dict(item) for item in parsed["records"] if isinstance(item, dict)]
        raise ValueError("JSON file must contain a list of objects or {'records': [...]}")

    @staticmethod
    def _read_jsonl(path: Path) -> list[dict[str, Any]]:
        records: list[dict[str, Any]] = []
        with path.open("r", encoding="utf-8-sig", errors="replace") as fh:
            for line in fh:
                stripped = line.strip()
                if not stripped:
                    continue
                item = json.loads(stripped)
                if isinstance(item, dict):
                    records.append(item)
        return records
