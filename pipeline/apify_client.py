from __future__ import annotations
import re
from dataclasses import dataclass, field
from typing import Optional
import httpx


class ApifyError(Exception):
    pass


@dataclass
class BestsellerCandidate:
    asin: str
    rank: int           # BSR within its source list (1-indexed)
    source_url: str     # which list it came from


@dataclass
class ApifyVariant:
    asin: str
    price: Optional[float]
    options: dict[str, str]  # e.g. {"color": "Red", "size": "M"}


@dataclass
class ApifyProduct:
    asin: str
    title: str
    brand: Optional[str]
    categories: list[str]
    price_amount: Optional[float]
    price_currency: Optional[str]
    features: list[str]
    description: Optional[str]
    images: list[str]
    variants: list[ApifyVariant] = field(default_factory=list)
    reviews_count: Optional[int] = None


_VARIANT_KEYS = ("color", "size", "style", "pattern", "material", "flavor")

_ASIN_RE = re.compile(r"/dp/([A-Z0-9]{10})(?:[/?]|$)", re.IGNORECASE)

# UK / GB → amazon.co.uk; default fallback to US.
_COUNTRY_DOMAIN = {
    "GB": "amazon.co.uk", "UK": "amazon.co.uk",
    "US": "amazon.com",   "DE": "amazon.de",
    "FR": "amazon.fr",    "IT": "amazon.it",
    "ES": "amazon.es",    "CA": "amazon.ca",
}

_CURRENCY_SYMBOL_TO_ISO = {
    "£": "GBP", "$": "USD", "€": "EUR",
    "¥": "JPY", "₹": "INR", "C$": "CAD", "A$": "AUD",
}


def _normalize_currency(raw: str | None) -> str | None:
    """Convert currency symbol from Apify ('£', '$') to ISO code ('GBP', 'USD').
    Returns the raw input if it's already an ISO-3 code, else None for unknown symbols."""
    if not raw:
        return None
    raw = raw.strip()
    if raw in _CURRENCY_SYMBOL_TO_ISO:
        return _CURRENCY_SYMBOL_TO_ISO[raw]
    if len(raw) == 3 and raw.isalpha():  # already an ISO code like 'GBP'
        return raw.upper()
    return None  # unknown symbol — don't pass garbage to Shopify


def _extract_options(raw: dict) -> dict[str, str]:
    return {k: raw[k] for k in _VARIANT_KEYS if k in raw and raw[k]}


def _option_key_from_attribute(attr_key: str) -> str:
    """Map an Apify variantAttributes 'key' field (e.g. 'Size Name', 'Color Name')
    to one of our canonical option keys ('size', 'color', etc.) when possible.
    Falls back to a lowercased token of the original (e.g. 'flavour name' → 'flavour')."""
    if not attr_key:
        return "option"
    low = attr_key.lower()
    for k in _VARIANT_KEYS:
        if k in low:
            return k
    # Strip trailing " name" Amazon often appends
    cleaned = low.replace(" name", "").strip()
    return cleaned or "option"


def _parse_variants(d: dict) -> list["ApifyVariant"]:
    """Build ApifyVariant list from the actor's raw payload.

    The free `junglee~free-amazon-product-scraper` actor splits variant data across
    three fields:
      - variantAsins:      list[str]  — ASINs of related variants
      - variantAttributes: list[{key, value}]  — describes the option AXES (e.g.
                           [{"key":"Size Name","value":"6 Weeks (1 Pack)"}]) where
                           `value` is the CURRENT item's value for that axis.
      - variantDetails:    list[{name, asin, price, images, ...}] — per-variant
                           details. `name` is the value the variant takes on the axis.
    For products with one axis (the common case), we map each variantDetails entry
    to one ApifyVariant whose `options` is `{axis_key: detail.name}`.

    Some actors instead return a `variants` list with embedded option keys
    (color/size/etc.); fall back to that shape via `_extract_options`."""
    # Modern shape: variantDetails + variantAttributes
    details = d.get("variantDetails") or []
    attrs = d.get("variantAttributes") or []
    if details and attrs:
        axis_key = _option_key_from_attribute(attrs[0].get("key", ""))
        return [
            ApifyVariant(
                asin=det.get("asin", "") or "",
                price=det.get("price"),
                options={axis_key: det["name"]} if det.get("name") else {},
            )
            for det in details
            if det.get("asin") or det.get("name")
        ]
    # Legacy / alternate shape: single `variants` array with embedded option keys
    return [
        ApifyVariant(
            asin=v.get("asin", "") or "",
            price=v.get("price"),
            options=_extract_options(v),
        )
        for v in (d.get("variants") or [])
    ]


def _parse_asin_from_url(url: str | None) -> str | None:
    if not url:
        return None
    m = _ASIN_RE.search(url)
    return m.group(1).upper() if m else None


class ApifyClient:
    BASE = "https://api.apify.com/v2"

    def __init__(self, *, token: str, movers_actor: str, product_actor: str,
                 timeout: float = 120.0):
        self.token = token
        self.movers_actor = movers_actor
        self.product_actor = product_actor
        self.timeout = timeout

    def _product_actor_url_field(self) -> str:
        """Different Amazon scrapers use different field names for the URL list.
        Paid junglee~Amazon-crawler uses `categoryOrProductUrls`; the free
        scrapers use `categoryUrls`. Map by actor ID."""
        if "Amazon-crawler" in self.product_actor or "amazon-crawler" in self.product_actor:
            return "categoryOrProductUrls"
        return "categoryUrls"

    def _run_actor(self, actor_id: str, body: dict) -> list[dict]:
        url = f"{self.BASE}/acts/{actor_id}/run-sync-get-dataset-items"
        params = {"token": self.token}
        try:
            r = httpx.post(url, params=params, json=body, timeout=self.timeout)
        except httpx.HTTPError as e:
            raise ApifyError(f"apify request failed: {e}") from e
        if r.status_code >= 400:
            raise ApifyError(f"apify {actor_id} returned {r.status_code}: {r.text[:200]}")
        return r.json()

    def fetch_bestsellers_pool(self, *, source_urls: list[str],
                               per_source_limit: int = 100
                               ) -> list[BestsellerCandidate]:
        """Run the bestsellers actor against EACH source URL, return combined candidates.
        Deduplicates by ASIN (keeps the lowest rank if seen multiple times)."""
        seen: dict[str, BestsellerCandidate] = {}
        for url in source_urls:
            items = self._run_actor(self.movers_actor, {
                "categoryUrls": [url],
                "maxItemsPerStartUrl": per_source_limit,
            })
            for idx, item in enumerate(items):
                # Actor returns no `asin` field — parse from product url.
                asin = _parse_asin_from_url(item.get("url"))
                if not asin:
                    continue
                # Prefer `position` (Amazon's BSR ordinal), else fall back to list index.
                rank = int(item.get("position") or (idx + 1))
                existing = seen.get(asin)
                if existing is None or rank < existing.rank:
                    seen[asin] = BestsellerCandidate(asin=asin, rank=rank, source_url=url)
        return list(seen.values())

    def fetch_product_detail(self, asin: str, *, country_code: str = "US") -> ApifyProduct:
        domain = _COUNTRY_DOMAIN.get(country_code.upper(), "amazon.com")
        product_url = f"https://www.{domain}/dp/{asin}"
        input_body = {
            self._product_actor_url_field(): [{"url": product_url}],
            "maxItemsPerStartUrl": 1,
            "scrapeProductDetails": True,
        }
        # Paid Amazon-crawler also accepts countryCode for delivery targeting.
        if "Amazon-crawler" in self.product_actor or "amazon-crawler" in self.product_actor:
            input_body["countryCode"] = country_code.upper()
        items = self._run_actor(self.product_actor, input_body)
        if not items:
            raise ApifyError(f"no detail returned for asin={asin}")
        d = items[0]
        # Detect Apify error envelope (some actors return {"error": ..., "errorDescription": ...}
        # rather than a 4xx HTTP status; if we see one, treat as failure.
        if "error" in d and "title" not in d:
            raise ApifyError(
                f"actor returned error for asin={asin}: "
                f"{d.get('error')!r} {d.get('errorDescription', '')[:200]}"
            )
        price = d.get("price") or {}
        list_price = d.get("listPrice") or {}
        # Some scrapers return price as a number, not an object — normalize.
        if isinstance(price, (int, float)):
            price = {"value": float(price)}
        elif isinstance(price, str):
            # e.g. "£12.99" → strip non-numeric
            m = re.search(r"[\d.]+", price)
            price = {"value": float(m.group(0))} if m else {}
        # If main price missing but listPrice present, fall back
        if not (isinstance(price, dict) and price.get("value")) and isinstance(list_price, dict):
            price = list_price

        price_amount = price.get("value") if isinstance(price, dict) else None
        # Normalize currency: actor returns "£" / "$" symbols; Shopify expects ISO codes.
        currency_raw = price.get("currency") if isinstance(price, dict) else None
        if not currency_raw:
            currency_raw = d.get("currency")
        currency = _normalize_currency(currency_raw)

        # Categories: actor returns `breadCrumbs` as a "A > B > C" string, not an array.
        # Split it for our blocked-category checks.
        bc = d.get("breadCrumbs")
        if isinstance(bc, str) and bc.strip():
            categories = [c.strip() for c in bc.split(">") if c.strip()]
        else:
            categories = d.get("categories", []) or []  # legacy fallback

        # Images: prefer highResolutionImages, fall back to galleryThumbnails, then thumbnail/images
        images = (
            d.get("highResolutionImages")
            or d.get("galleryThumbnails")
            or d.get("images")
            or ([d["thumbnailImage"]] if d.get("thumbnailImage") else
                [d["thumbnail"]] if d.get("thumbnail") else [])
        )

        # Description: actor often returns null description but populates features.
        description = d.get("description")

        reviews_count_raw = (
            d.get("reviewsCount")
            or d.get("ratingsTotal")
            or (d.get("reviews", {}) or {}).get("total")
            or d.get("numberOfReviews")
        )
        reviews_count = int(reviews_count_raw) if reviews_count_raw is not None else None
        return ApifyProduct(
            asin=d.get("asin", asin),  # fall back to requested ASIN
            title=d.get("title") or d.get("name") or "",  # actor may use either
            brand=d.get("brand"),
            categories=categories,
            price_amount=price_amount,
            price_currency=currency,
            features=d.get("features", []) or d.get("bullets", []) or [],
            description=description,
            images=images,
            variants=_parse_variants(d),
            reviews_count=reviews_count,
        )
