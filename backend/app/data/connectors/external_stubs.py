from typing import Any

from app.core.enums import EtlDataDomain
from app.data.connectors.base import BaseDataConnector, ConnectorBatch


class ShopifyConnector(BaseDataConnector):
    """External connector stub for Shopify Admin API (planned for Stage 5B)."""

    name = "shopify_api"

    def fetch(self, data_domain: EtlDataDomain, **kwargs: Any) -> ConnectorBatch:
        raise NotImplementedError(
            "ShopifyConnector is not enabled in MVP without live Shopify Admin API credentials. "
            "Use LocalFileConnector to import file-based slices."
        )


class AmazonSPConnector(BaseDataConnector):
    """External connector stub for Amazon Selling Partner API (planned for Stage 5B)."""

    name = "amazon_sp_api"

    def fetch(self, data_domain: EtlDataDomain, **kwargs: Any) -> ConnectorBatch:
        raise NotImplementedError(
            "AmazonSPConnector is not enabled in MVP without live Amazon SP-API credentials. "
            "Use LocalFileConnector to import file-based slices."
        )


class MetaAdsConnector(BaseDataConnector):
    """External connector stub for Meta Marketing API (planned for Stage 5B)."""

    name = "meta_ads_api"

    def fetch(self, data_domain: EtlDataDomain, **kwargs: Any) -> ConnectorBatch:
        raise NotImplementedError(
            "MetaAdsConnector is not enabled in MVP without live Meta Marketing API credentials. "
            "Use LocalFileConnector to import file-based slices."
        )
