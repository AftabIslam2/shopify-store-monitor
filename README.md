# Shopify Store Product, Pricing & Stock Monitor

Fast, lightweight Apify Actor to extract structured product catalogs, variant-level pricing, discount percentages, SKUs, and live stock availability from any public Shopify store or collection.

## Key Features

- **Full Store or Specific Collection:** Scrape an entire Shopify store (`https://store.com`) or target a specific collection (`https://store.com/collections/mens`).
- **Auto Currency & Store Metadata:** Automatically detects store name, currency (`USD`, `EUR`, `GBP`, etc.), and `.myshopify.com` domain.
- **Pricing & Discount Analytics:** Calculates `minPrice`, `maxPrice`, `compareAtPrice`, and `maxDiscountPercent` per product and per variant.
- **Live Stock Tracking:** Shows `inStock`, `availableVariantsCount`, and per-variant `available` status.
- **Flexible Output Modes:**
  - `products` — One row per product with a nested `variants` array.
  - `variants` — One row per SKU/variant (ready for Excel/CSV inventory and price tracking).
- **Keyword & Stock Filters:** Filter results by keywords or extract only in-stock items to save run costs.
- **Built-in Retries & Proxy Support:** Handles HTTP 429 rate limits gracefully with Apify Proxy integration.

## Input Example

```json
{
  "storeUrls": [
    "https://www.allbirds.com",
    "https://www.gymshark.com/collections/mens"
  ],
  "outputMode": "products",
  "maxProductsPerStore": 250,
  "onlyInStock": false,
  "searchKeywords": [],
  "includeDescription": true,
  "requestDelayMs": 300,
  "proxyConfiguration": {
    "useApifyProxy": true
  }
}
```

## Output Example (`products` mode)

```json
{
  "storeUrl": "https://www.allbirds.com",
  "storeName": "Allbirds",
  "currency": "USD",
  "productId": 1001,
  "title": "Merino Wool Runner",
  "productUrl": "https://www.allbirds.com/products/merino-wool-runner",
  "vendor": "Allbirds",
  "productType": "Shoes",
  "inStock": true,
  "availableVariantsCount": 1,
  "totalVariantsCount": 2,
  "minPrice": 88.0,
  "maxPrice": 110.0,
  "compareAtPrice": 110.0,
  "maxDiscountPercent": 20.0,
  "mainImage": "https://cdn.shopify.com/img1.jpg",
  "variants": [
    {
      "variantId": 2001,
      "title": "Black / US 9",
      "sku": "MW-BLK-9",
      "price": 88.0,
      "compareAtPrice": 110.0,
      "discountPercent": 20.0,
      "available": true
    }
  ]
}
```

## Use Cases

- **Competitor Price & Discount Monitoring:** Schedule daily/hourly runs to track competitor price drops and sales.
- **Inventory & Restock Alerts:** Connect to **n8n**, **Make**, or **Zapier** to alert your team when competitor SKUs go out of stock or restock.
- **E-commerce Catalog Sync & Market Research:** Export clean CSV/JSON datasets for market analysis or AI agents.
