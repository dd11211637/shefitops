from abc import ABC, abstractmethod
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.db.models import Product, PublishTask


class PublisherAdapter(ABC):
    """Abstract write adapter invoked ONLY after admin approval + action_hash verification."""

    name: str = "base"

    @abstractmethod
    def publish(self, db: Session, task: PublishTask, product: Product) -> dict[str, Any]:
        """Apply approved payload to target catalog/channel and return apply summary."""


class LocalCatalogMockAdapter(PublisherAdapter):
    """Atomically updates products.current_listing_json and bumps listing_version."""

    name = "local_mock"

    def publish(self, db: Session, task: PublishTask, product: Product) -> dict[str, Any]:
        proposed = task.proposed_payload_json or {}
        new_listing = dict(product.current_listing_json or {})
        if isinstance(proposed.get("listing_draft"), dict):
            new_listing.update(proposed["listing_draft"])
        elif proposed:
            new_listing["last_approved_package"] = proposed

        if isinstance(proposed.get("creative_pack"), dict):
            new_listing["creative_pack"] = proposed["creative_pack"]
        if isinstance(proposed.get("ads_plan"), dict):
            new_listing["ads_plan"] = proposed["ads_plan"]

        product.current_listing_json = new_listing
        product.listing_version = int(product.listing_version) + 1
        product.updated_at = datetime.now(UTC)
        db.flush()
        return {
            "adapter": self.name,
            "sku_code": product.sku_code,
            "new_listing_version": product.listing_version,
            "target_channel": task.target_channel,
        }


def get_publisher() -> PublisherAdapter:
    adapter_name = get_settings().publisher_adapter.strip().lower()
    if adapter_name == "local_mock":
        return LocalCatalogMockAdapter()
    raise NotImplementedError(
        f"PublisherAdapter '{adapter_name}' is not implemented in MVP; use 'local_mock'."
    )
