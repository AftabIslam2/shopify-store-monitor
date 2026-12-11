"""Core Shopify public JSON extraction, normalization, and filtering logic."""

from __future__ import annotations

import asyncio
import logging
import re
from dataclasses import dataclass
from typing import Any, Callable
from urllib.parse import urlparse

from bs4 import BeautifulSoup

DEFAULT_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "en-US,en;q=0.9",
}

SHOPIFY_PAGE_LIMIT = 250
RETRYABLE_STATUS_CODES = {429, 500, 502, 503, 504}


@dataclass(frozen=True)
class StoreTarget:
    """Normalized Shopify store or collection endpoint target."""

    original_url: str
    base_url: str
    collection_handle: str | None

    @property
    def products_endpoint(self) -> str:
        """Return the paginated Shopify products.json endpoint URL."""
        if self.collection_handle:
            return f"{self.base_url}/collections/{self.collection_handle}/products.json"
        return f"{self.base_url}/products.json"

    @property
    def meta_endpoint(self) -> str:
        """Return the Shopify store meta.json endpoint URL."""
        return f"{self.base_url}/meta.json"


def parse_store_target(raw_url: str) -> StoreTarget:
    """Normalize a raw Shopify store or collection URL into a StoreTarget."""
    cleaned = raw_url.strip()
    if not cleaned:
        raise ValueError("Store URL cannot be empty.")

    if not re.match(r"^https?://", cleaned, flags=re.IGNORECASE):
        cleaned = f"https://{cleaned}"

    parsed = urlparse(cleaned)
    if not parsed.netloc:
        raise ValueError(f"Invalid store URL: {raw_url}")

    base_url = f"{parsed.scheme.lower()}://{parsed.netloc.lower()}"
    path_parts = [part for part in parsed.path.split("/") if part]

    collection_handle: str | None = None
    if len(path_parts) >= 2 and path_parts[0].lower() == "collections":
        candidate = path_parts[1]
        if candidate.lower() != "all":
            collection_handle = candidate

    return StoreTarget(
        original_url=raw_url,
        base_url=base_url,
        collection_handle=collection_handle,
    )


def strip_html(html_text: str | None) -> str:
    """Convert product HTML description into clean plain text."""
    if not html_text:
        return ""
    soup = BeautifulSoup(html_text, "html.parser")
    text = soup.get_text(separator=" ", strip=True)
    text = re.sub(r"\s+([,.;:!?])", r"\1", text)
    return re.sub(r"\s+", " ", text).strip()


def parse_float(value: Any) -> float | None:
    """Safely parse numeric strings or numbers into float."""
    if value is None or value == "":
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def compute_discount_percent(price: float | None, compare_at: float | None) -> float:
    """Compute percentage discount when compare_at exceeds price."""
    if price is None or compare_at is None or compare_at <= 0 or price >= compare_at:
        return 0.0
    return round(((compare_at - price) / compare_at) * 100, 2)


def matches_keywords(product: dict[str, Any], keywords: list[str]) -> bool:
    """Return True if keywords is empty or any keyword matches product metadata."""
    normalized_keywords = [kw.strip().lower() for kw in keywords if kw.strip()]
    if not normalized_keywords:
        return True

    tags = product.get("tags") or []
    tags_text = " ".join(tags) if isinstance(tags, list) else str(tags)
    haystack = " ".join(
        [
            str(product.get("title") or ""),
            str(product.get("vendor") or ""),
            str(product.get("product_type") or ""),
            str(product.get("handle") or ""),
            tags_text,
        ]
    ).lower()
    return any(kw in haystack for kw in normalized_keywords)


def _build_variant_image_map(raw_images: list[dict[str, Any]]) -> dict[int, str]:
    """Map Shopify image_id -> src URL for quick variant image lookup."""
    image_map: dict[int, str] = {}
    for img in raw_images or []:
        src = img.get("src")
        img_id = img.get("id")
        if img_id and src:
            image_map[int(img_id)] = src
    return image_map


def _normalize_variant(
    variant: dict[str, Any],
    image_map: dict[int, str],
) -> dict[str, Any]:
    """Normalize a single Shopify variant record."""
    price = parse_float(variant.get("price"))
    compare_at = parse_float(variant.get("compare_at_price"))
    featured_image = variant.get("featured_image") or {}
    image_url = featured_image.get("src")
    if not image_url and variant.get("image_id"):
        image_url = image_map.get(int(variant["image_id"]))

    return {
        "variantId": variant.get("id"),
        "title": variant.get("title"),
        "sku": variant.get("sku") or None,
        "price": price,
        "compareAtPrice": compare_at,
        "discountPercent": compute_discount_percent(price, compare_at),
        "available": bool(variant.get("available", False)),
        "option1": variant.get("option1"),
        "option2": variant.get("option2"),
        "option3": variant.get("option3"),
        "grams": variant.get("grams"),
        "requiresShipping": variant.get("requires_shipping"),
        "taxable": variant.get("taxable"),
        "imageUrl": image_url,
        "updatedAt": variant.get("updated_at"),
    }


def normalize_product(
    raw_product: dict[str, Any],
    target: StoreTarget,
    store_meta: dict[str, Any],
    include_description: bool = True,
) -> dict[str, Any]:
    """Normalize a raw Shopify product JSON object into a structured dataset item."""
    raw_images = raw_product.get("images") or []
    image_urls = [img["src"] for img in raw_images if img.get("src")]
    image_map = _build_variant_image_map(raw_images)

    variants = [
        _normalize_variant(v, image_map) for v in (raw_product.get("variants") or [])
    ]
    prices = [v["price"] for v in variants if v["price"] is not None]
    compare_prices = [
        v["compareAtPrice"] for v in variants if v["compareAtPrice"] is not None
    ]
    discounts = [v["discountPercent"] for v in variants]
    available_count = sum(1 for v in variants if v["available"])

    handle = raw_product.get("handle") or ""
    tags = raw_product.get("tags") or []
    if isinstance(tags, str):
        tags = [t.strip() for t in tags.split(",") if t.strip()]

    item: dict[str, Any] = {
        "storeUrl": target.base_url,
        "storeName": store_meta.get("name"),
        "myshopifyDomain": store_meta.get("myshopify_domain"),
        "currency": store_meta.get("currency"),
        "collectionHandle": target.collection_handle,
        "productId": raw_product.get("id"),
        "title": raw_product.get("title"),
        "handle": handle,
        "productUrl": f"{target.base_url}/products/{handle}" if handle else target.base_url,
        "vendor": raw_product.get("vendor"),
        "productType": raw_product.get("product_type"),
        "tags": tags,
        "inStock": available_count > 0,
        "availableVariantsCount": available_count,
        "totalVariantsCount": len(variants),
        "minPrice": min(prices) if prices else None,
        "maxPrice": max(prices) if prices else None,
        "compareAtPrice": max(compare_prices) if compare_prices else None,
        "maxDiscountPercent": max(discounts) if discounts else 0.0,
        "mainImage": image_urls[0] if image_urls else None,
        "images": image_urls,
        "publishedAt": raw_product.get("published_at"),
        "createdAt": raw_product.get("created_at"),
        "updatedAt": raw_product.get("updated_at"),
        "variants": variants,
    }

    if include_description:
        item["description"] = strip_html(raw_product.get("body_html"))

    return item


def expand_product_to_variants(
    product_item: dict[str, Any],
    only_in_stock: bool = False,
) -> list[dict[str, Any]]:
    """Flatten a normalized product item into one row per SKU/variant."""
    variants = product_item.get("variants") or []
    rows: list[dict[str, Any]] = []
    base_fields = {k: v for k, v in product_item.items() if k != "variants"}

    for variant in variants:
        if only_in_stock and not variant.get("available"):
            continue
        row = {
            **base_fields,
            "variantId": variant.get("variantId"),
            "variantTitle": variant.get("title"),
            "sku": variant.get("sku"),
            "price": variant.get("price"),
            "variantCompareAtPrice": variant.get("compareAtPrice"),
            "discountPercent": variant.get("discountPercent"),
            "variantAvailable": variant.get("available"),
            "option1": variant.get("option1"),
            "option2": variant.get("option2"),
            "option3": variant.get("option3"),
            "grams": variant.get("grams"),
            "variantImageUrl": variant.get("imageUrl") or product_item.get("mainImage"),
        }
        rows.append(row)

    return rows


async def fetch_json_with_retries(
    client: Any,
    url: str,
    params: dict[str, Any] | None = None,
    max_retries: int = 3,
    logger: logging.Logger | None = None,
) -> dict[str, Any] | None:
    """Fetch JSON from URL with backoff for rate limits and transient server errors."""
    for attempt in range(max_retries + 1):
        try:
            response = await client.get(url, params=params, follow_redirects=True)
        except Exception as exc:
            if attempt >= max_retries:
                if logger:
                    logger.warning("Request failed for %s: %s", url, exc)
                return None
            await asyncio.sleep(1.5 * (2**attempt))
            continue

        if response.status_code == 200:
            try:
                return response.json()
            except ValueError:
                if logger:
                    logger.warning("Non-JSON response returned from %s", url)
                return None

        if response.status_code in RETRYABLE_STATUS_CODES and attempt < max_retries:
            retry_after = parse_float(response.headers.get("Retry-After"))
            delay = retry_after if retry_after and retry_after > 0 else 2.0 * (2**attempt)
            if logger:
                logger.info(
                    "HTTP %s from %s — retrying in %.1fs (attempt %d/%d)",
                    response.status_code,
                    url,
                    delay,
                    attempt + 1,
                    max_retries,
                )
            await asyncio.sleep(delay)
            continue

        if logger:
            logger.warning("HTTP %s from %s — skipping endpoint.", response.status_code, url)
        return None

    return None


async def fetch_store_metadata(
    client: Any,
    target: StoreTarget,
    logger: logging.Logger | None = None,
) -> dict[str, Any]:
    """Fetch basic store metadata (name, currency, myshopify domain) via /meta.json."""
    data = await fetch_json_with_retries(
        client,
        target.meta_endpoint,
        max_retries=1,
        logger=logger,
    )
    if not isinstance(data, dict):
        return {"name": None, "currency": None, "myshopify_domain": None}
    return {
        "name": data.get("name"),
        "currency": data.get("currency"),
        "myshopify_domain": data.get("myshopify_domain"),
    }


async def scrape_shopify_target(
    client: Any,
    target: StoreTarget,
    *,
    output_mode: str = "products",
    max_products: int = 0,
    only_in_stock: bool = False,
    search_keywords: list[str] | None = None,
    include_description: bool = True,
    request_delay_ms: int = 300,
    on_batch: Callable[[list[dict[str, Any]]], Any] | None = None,
    logger: logging.Logger | None = None,
) -> int:
    """Paginate through a Shopify store/collection and emit normalized dataset rows.

    Returns total number of emitted dataset rows.
    """
    keywords = search_keywords or []
    store_meta = await fetch_store_metadata(client, target, logger=logger)

    emitted_count = 0
    matched_products_count = 0
    page = 1

    while True:
        payload = await fetch_json_with_retries(
            client,
            target.products_endpoint,
            params={"limit": SHOPIFY_PAGE_LIMIT, "page": page},
            logger=logger,
        )
        if not payload or not isinstance(payload, dict):
            break

        raw_products = payload.get("products") or []
        if not raw_products:
            break

        batch: list[dict[str, Any]] = []
        reached_limit = False

        for raw_product in raw_products:
            if not matches_keywords(raw_product, keywords):
                continue

            normalized = normalize_product(
                raw_product,
                target=target,
                store_meta=store_meta,
                include_description=include_description,
            )

            if only_in_stock and not normalized["inStock"]:
                continue

            matched_products_count += 1
            if output_mode == "variants":
                batch.extend(
                    expand_product_to_variants(normalized, only_in_stock=only_in_stock)
                )
            else:
                batch.append(normalized)

            if max_products > 0 and matched_products_count >= max_products:
                reached_limit = True
                break

        if batch:
            emitted_count += len(batch)
            if on_batch:
                should_stop = await on_batch(batch)
                if should_stop:
                    break

        if reached_limit or len(raw_products) < SHOPIFY_PAGE_LIMIT:
            break

        page += 1
        if request_delay_ms > 0:
            await asyncio.sleep(request_delay_ms / 1000.0)

    return emitted_count
