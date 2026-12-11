"""Apify Actor entrypoint for Shopify Store Product, Pricing & Stock Monitor."""

from __future__ import annotations

import asyncio
from typing import Any

import httpx
from apify import Actor

from src.shopify_client import (
    DEFAULT_HEADERS,
    StoreTarget,
    parse_store_target,
    scrape_shopify_target,
)

CHARGE_EVENT_NAME = "product-scraped"


async def _build_http_client(proxy_url: str | None) -> httpx.AsyncClient:
    """Create a configured async HTTP client with optional Apify proxy."""
    return httpx.AsyncClient(
        headers=DEFAULT_HEADERS,
        proxy=proxy_url,
        timeout=httpx.Timeout(30.0, connect=15.0),
    )


async def main() -> None:
    """Run the Shopify Store Product, Pricing & Stock Monitor Actor."""
    async with Actor:
        actor_input = await Actor.get_input() or {}

        raw_urls: list[str] = actor_input.get("storeUrls") or []
        if not raw_urls:
            raise ValueError("Input 'storeUrls' must contain at least one Shopify store URL.")

        output_mode: str = actor_input.get("outputMode", "products")
        max_products: int = int(actor_input.get("maxProductsPerStore", 250))
        only_in_stock: bool = bool(actor_input.get("onlyInStock", False))
        search_keywords: list[str] = actor_input.get("searchKeywords") or []
        include_description: bool = bool(actor_input.get("includeDescription", True))
        request_delay_ms: int = int(actor_input.get("requestDelayMs", 300))

        targets: list[StoreTarget] = []
        for raw_url in raw_urls:
            try:
                targets.append(parse_store_target(raw_url))
            except ValueError as exc:
                Actor.log.warning("Skipping invalid URL %r: %s", raw_url, exc)

        if not targets:
            raise ValueError("No valid Shopify store URLs provided.")

        proxy_url: str | None = None
        proxy_input = actor_input.get("proxyConfiguration")
        if proxy_input:
            proxy_config = await Actor.create_proxy_configuration(
                actor_proxy_input=proxy_input
            )
            if proxy_config:
                proxy_url = await proxy_config.new_url()

        budget_exhausted = False
        total_pushed = 0

        async def handle_batch(batch: list[dict[str, Any]]) -> bool:
            """Push batch to Apify dataset and trigger Pay-Per-Event charge."""
            nonlocal budget_exhausted, total_pushed
            charge_result = await Actor.push_data(
                batch,
                charged_event_name=CHARGE_EVENT_NAME,
            )
            total_pushed += len(batch)

            if getattr(charge_result, "event_charge_limit_reached", False):
                Actor.log.info(
                    "User max cost limit reached after pushing %d items. Stopping early.",
                    total_pushed,
                )
                budget_exhausted = True
                return True
            return False

        async with await _build_http_client(proxy_url) as client:
            for target in targets:
                if budget_exhausted:
                    break

                Actor.log.info("Scraping Shopify target: %s", target.products_endpoint)
                count = await scrape_shopify_target(
                    client,
                    target,
                    output_mode=output_mode,
                    max_products=max_products,
                    only_in_stock=only_in_stock,
                    search_keywords=search_keywords,
                    include_description=include_description,
                    request_delay_ms=request_delay_ms,
                    on_batch=handle_batch,
                    logger=Actor.log,
                )
                Actor.log.info("Finished %s — emitted %d rows.", target.base_url, count)

        Actor.log.info("Run complete. Total rows pushed: %d", total_pushed)


if __name__ == "__main__":
    asyncio.run(main())
