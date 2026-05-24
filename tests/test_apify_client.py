import json
import httpx
import respx
import pytest
from pipeline.apify_client import ApifyClient, ApifyError, BestsellerCandidate


@pytest.fixture
def client(settings):
    return ApifyClient(token=settings.apify_token,
                       movers_actor=settings.apify_movers_actor,
                       product_actor=settings.apify_product_actor)


MOVERS_URL = "https://api.apify.com/v2/acts/junglee~amazon-bestsellers/run-sync-get-dataset-items"
PRODUCT_URL = "https://api.apify.com/v2/acts/junglee~free-amazon-product-scraper/run-sync-get-dataset-items"


@respx.mock
def test_fetch_bestsellers_pool_returns_candidates(client):
    """Happy path: items with position + url → correct asin (parsed) and rank."""
    respx.post(MOVERS_URL).mock(return_value=httpx.Response(200, json=[
        {"position": 1, "url": "https://www.amazon.co.uk/dp/B000AAA111/ref=zg_bs",
         "name": "Widget A", "price": 9.99, "currency": "GBP"},
        {"position": 2, "url": "https://www.amazon.co.uk/dp/B000BBB222/ref=zg_bs",
         "name": "Widget B", "price": 14.99, "currency": "GBP"},
    ]))
    pool = client.fetch_bestsellers_pool(source_urls=["https://www.amazon.co.uk/gp/bestsellers/kitchen"])
    assert len(pool) == 2
    assert all(isinstance(c, BestsellerCandidate) for c in pool)
    by_asin = {c.asin: c for c in pool}
    assert by_asin["B000AAA111"].rank == 1
    assert by_asin["B000BBB222"].rank == 2


@respx.mock
def test_fetch_bestsellers_pool_multi_source_combines_and_deduplicates(client):
    """Two sources: same ASIN in both; lower position wins."""
    call_count = {"n": 0}

    def handler(request):
        call_count["n"] += 1
        if call_count["n"] == 1:
            return httpx.Response(200, json=[
                {"position": 1, "url": "https://www.amazon.co.uk/dp/AAAAAAAAAA/"},
                {"position": 2, "url": "https://www.amazon.co.uk/dp/BBBBBBBBBB/"},
            ])
        return httpx.Response(200, json=[
            {"position": 1, "url": "https://www.amazon.co.uk/dp/BBBBBBBBBB/"},
            {"position": 2, "url": "https://www.amazon.co.uk/dp/CCCCCCCCCC/"},
        ])

    respx.post(MOVERS_URL).mock(side_effect=handler)
    pool = client.fetch_bestsellers_pool(source_urls=["https://u1", "https://u2"])
    by_asin = {c.asin: c for c in pool}
    # All three unique ASINs present
    assert set(by_asin.keys()) == {"AAAAAAAAAA", "BBBBBBBBBB", "CCCCCCCCCC"}
    # BBBBBBBBBB appeared in both sources; lower position (1) from second source wins
    assert by_asin["BBBBBBBBBB"].rank == 1
    assert by_asin["BBBBBBBBBB"].source_url == "https://u2"


@respx.mock
def test_fetch_bestsellers_pool_fallback_rank_from_index_when_position_missing(client):
    """When `position` is absent, use list index+1 as rank."""
    respx.post(MOVERS_URL).mock(return_value=httpx.Response(200, json=[
        {"url": "https://www.amazon.co.uk/dp/AAAAAAAAAA/"},   # no position field
        {"url": "https://www.amazon.co.uk/dp/BBBBBBBBBB/"},   # no position field
    ]))
    pool = client.fetch_bestsellers_pool(source_urls=["https://u"])
    by_asin = {c.asin: c for c in pool}
    assert by_asin["AAAAAAAAAA"].rank == 1
    assert by_asin["BBBBBBBBBB"].rank == 2


@respx.mock
def test_pool_sends_correct_input_shape(client):
    """Request body uses flat string categoryUrls + maxItemsPerStartUrl."""
    captured = {}

    def handler(request):
        captured["body"] = json.loads(request.content)
        return httpx.Response(200, json=[
            {"position": 1, "url": "https://www.amazon.co.uk/dp/B0AAAA1111/foo",
             "name": "Widget", "price": 9.99, "currency": "GBP"},
        ])

    respx.post(MOVERS_URL).mock(side_effect=handler)
    pool = client.fetch_bestsellers_pool(
        source_urls=["https://amazon.co.uk/gp/bestsellers/kitchen"],
        per_source_limit=50,
    )
    assert captured["body"]["categoryUrls"] == ["https://amazon.co.uk/gp/bestsellers/kitchen"]
    assert captured["body"]["maxItemsPerStartUrl"] == 50
    # Confirm no old field names leak through
    assert "startUrls" not in captured["body"]
    assert "maxItems" not in captured["body"]
    assert len(pool) == 1
    assert pool[0].asin == "B0AAAA1111"
    assert pool[0].rank == 1


@respx.mock
def test_fetch_product_detail_gb_constructs_amazon_co_uk_url(client):
    """GB country_code → URL uses amazon.co.uk domain in the request body."""
    captured = {}

    def handler(request):
        captured["body"] = json.loads(request.content)
        return httpx.Response(200, json=[{
            "asin": "B000AAA111",
            "title": "Cool Widget Pro",
            "brand": "Acme",
            "breadCrumbs": "Home & Kitchen",
            "price": {"value": 19.99, "currency": "GBP"},
            "features": ["Durable"],
            "description": "Nice.",
            "highResolutionImages": ["https://m.media-amazon.com/x.jpg"],
            "reviewsCount": 250,
        }])

    respx.post(PRODUCT_URL).mock(side_effect=handler)
    p = client.fetch_product_detail("B000AAA111", country_code="GB")
    # Free actor uses categoryUrls (not categoryOrProductUrls).
    sent_url = captured["body"]["categoryUrls"][0]["url"]
    assert "amazon.co.uk" in sent_url
    assert "/dp/B000AAA111" in sent_url
    assert captured["body"]["maxItemsPerStartUrl"] == 1
    assert captured["body"]["scrapeProductDetails"] is True
    # Free actor does not accept countryCode.
    assert "countryCode" not in captured["body"]
    assert p.asin == "B000AAA111"
    assert p.price_currency == "GBP"
    assert p.reviews_count == 250


@respx.mock
def test_fetch_product_detail_us_constructs_amazon_com_url(client):
    """US (default) country_code → URL uses amazon.com domain."""
    captured = {}

    def handler(request):
        captured["body"] = json.loads(request.content)
        return httpx.Response(200, json=[{
            "asin": "B000AAA111",
            "title": "Widget",
            "brand": None,
            "categories": [],
            "price": {"value": 9.99, "currency": "USD"},
            "features": [],
            "description": None,
            "images": [],
        }])

    respx.post(PRODUCT_URL).mock(side_effect=handler)
    p = client.fetch_product_detail("B000AAA111")  # default US
    sent_url = captured["body"]["categoryUrls"][0]["url"]
    assert "amazon.com" in sent_url
    assert "amazon.co.uk" not in sent_url
    assert p.asin == "B000AAA111"


@respx.mock
def test_fetch_product_detail_price_as_number_normalizes(client):
    """When price is a plain number (not object), it is normalized correctly."""
    respx.post(PRODUCT_URL).mock(return_value=httpx.Response(200, json=[{
        "asin": "B1",
        "title": "T",
        "price": 12.5,   # plain float, not {"value": ...}
        "currency": "GBP",
        "images": [],
    }]))
    p = client.fetch_product_detail("B1", country_code="GB")
    assert p.price_amount == 12.5
    assert p.price_currency == "GBP"


@respx.mock
def test_fetch_product_detail_reviews_count_fallback_fields(client):
    """reviews_count falls back through ratingsTotal → reviews.total → numberOfReviews."""
    # Test ratingsTotal fallback
    respx.post(PRODUCT_URL).mock(return_value=httpx.Response(200, json=[{
        "asin": "B1",
        "title": "T",
        "price": {},
        "images": [],
        "ratingsTotal": 123,
    }]))
    p = client.fetch_product_detail("B1")
    assert p.reviews_count == 123


@respx.mock
def test_fetch_product_detail_title_falls_back_to_name(client):
    """When `title` is absent, falls back to `name` field."""
    respx.post(PRODUCT_URL).mock(return_value=httpx.Response(200, json=[{
        "asin": "B2",
        "name": "Product via name field",
        "price": {},
        "images": [],
    }]))
    p = client.fetch_product_detail("B2")
    assert p.title == "Product via name field"


@respx.mock
def test_api_error_raises(client):
    """HTTP 500 from actor raises ApifyError."""
    respx.post(MOVERS_URL).mock(return_value=httpx.Response(500, text="server error"))
    with pytest.raises(ApifyError):
        client.fetch_bestsellers_pool(source_urls=["https://x"])


@respx.mock
def test_free_actor_uses_categoryUrls_field(settings):
    """The free product scraper uses `categoryUrls`, not `categoryOrProductUrls`.
    Verify the per-actor field-name mapping picks the right one."""
    free_client = ApifyClient(
        token=settings.apify_token,
        movers_actor=settings.apify_movers_actor,
        product_actor="junglee~free-amazon-product-scraper",
    )
    url = "https://api.apify.com/v2/acts/junglee~free-amazon-product-scraper/run-sync-get-dataset-items"
    captured = {}

    def handler(request):
        captured["body"] = json.loads(request.content)
        return httpx.Response(200, json=[{
            "asin": "B0FREE0001", "title": "X", "brand": None,
            "categories": [], "price": {"value": 1.0, "currency": "USD"},
            "features": [], "description": None, "images": [],
        }])

    respx.post(url).mock(side_effect=handler)
    free_client.fetch_product_detail("B0FREE0001", country_code="US")
    assert "categoryUrls" in captured["body"]
    assert "categoryOrProductUrls" not in captured["body"]
    # Free actor doesn't get countryCode (not in its schema).
    assert "countryCode" not in captured["body"]


@respx.mock
def test_fetch_product_detail_raises_on_error_envelope(client):
    """When the actor returns an error envelope ({"error": ..., "errorDescription": ...})
    instead of a product, ApifyError must be raised."""
    respx.post(PRODUCT_URL).mock(return_value=httpx.Response(200, json=[{
        "error": "no_results_found",
        "errorDescription": "No results were found for the given input.",
    }]))
    with pytest.raises(ApifyError, match="actor returned error for asin=B000AAA111"):
        client.fetch_product_detail("B000AAA111")


@respx.mock
def test_fetch_product_detail_parses_breadcrumbs_to_categories(client):
    """Free actor returns breadCrumbs as 'A > B > C'; parser must split it."""
    respx.post(PRODUCT_URL).mock(return_value=httpx.Response(200, json=[{
        "asin": "B0BREAD0001",
        "title": "Breadcrumb Widget",
        "brand": "Acme",
        "breadCrumbs": "Home & Kitchen > Appliances > Fans",
        "price": {"value": 29.99, "currency": "GBP"},
        "features": [],
        "description": None,
        "images": [],
    }]))
    p = client.fetch_product_detail("B0BREAD0001", country_code="GB")
    assert p.categories == ["Home & Kitchen", "Appliances", "Fans"]


@respx.mock
def test_fetch_product_detail_normalizes_currency_symbol(client):
    """Actor returns '£' symbol; parser must normalize it to ISO 'GBP'."""
    respx.post(PRODUCT_URL).mock(return_value=httpx.Response(200, json=[{
        "asin": "B0CURR0001",
        "title": "Currency Widget",
        "brand": None,
        "price": {"value": 18.99, "currency": "£"},
        "features": [],
        "description": None,
        "images": [],
    }]))
    p = client.fetch_product_detail("B0CURR0001", country_code="GB")
    assert p.price_currency == "GBP"
    assert p.price_amount == 18.99


@respx.mock
def test_fetch_product_detail_prefers_high_res_images(client):
    """highResolutionImages takes priority over galleryThumbnails and images."""
    respx.post(PRODUCT_URL).mock(return_value=httpx.Response(200, json=[{
        "asin": "B0IMG00001",
        "title": "Image Widget",
        "brand": None,
        "price": {"value": 9.99, "currency": "USD"},
        "features": [],
        "description": None,
        "highResolutionImages": [
            "https://cdn.example.com/hi-res-a.jpg",
            "https://cdn.example.com/hi-res-b.jpg",
        ],
        "galleryThumbnails": ["https://cdn.example.com/thumb.jpg"],
        "images": ["https://cdn.example.com/img.jpg"],
        "thumbnailImage": "https://cdn.example.com/single-thumb.jpg",
    }]))
    p = client.fetch_product_detail("B0IMG00001")
    assert p.images == [
        "https://cdn.example.com/hi-res-a.jpg",
        "https://cdn.example.com/hi-res-b.jpg",
    ]


@respx.mock
def test_fetch_product_detail_parses_variant_details_with_attributes(client):
    """The free actor returns variants split across variantDetails + variantAttributes.
    Our parser must combine them into ApifyVariant.options keyed by axis name."""
    respx.post(PRODUCT_URL).mock(return_value=httpx.Response(200, json=[{
        "asin": "B0C9VVCL12",
        "title": "Vitamin Capsules",
        "brand": "Acme",
        "price": {"value": 19.99, "currency": "GBP"},
        "features": [],
        "description": None,
        "images": [],
        "variantAttributes": [{"key": "Size Name", "value": "6 Weeks Supply (1 Pack)"}],
        "variantDetails": [
            {"asin": "B0C9VVCL12", "name": "6 Weeks Supply (1 Pack)", "price": None},
            {"asin": "B0GZPPWB7X", "name": "6 Months Supply (4 Packs)", "price": None},
        ],
        "variantAsins": ["B0C9VVCL12", "B0GZPPWB7X"],
    }]))
    p = client.fetch_product_detail("B0C9VVCL12")
    assert len(p.variants) == 2
    # Axis name "Size Name" → canonical key "size"
    assert p.variants[0].options == {"size": "6 Weeks Supply (1 Pack)"}
    assert p.variants[0].asin == "B0C9VVCL12"
    assert p.variants[1].options == {"size": "6 Months Supply (4 Packs)"}
    assert p.variants[1].asin == "B0GZPPWB7X"


@respx.mock
def test_fetch_product_detail_variants_no_axis_match_falls_back_to_generic_key(client):
    """When the axis name doesn't map to color/size/etc., use a stripped lowercase form."""
    respx.post(PRODUCT_URL).mock(return_value=httpx.Response(200, json=[{
        "asin": "B0SCENT001",
        "title": "Scented Candle",
        "brand": "Acme",
        "price": {"value": 12.99, "currency": "GBP"},
        "features": [], "description": None, "images": [],
        "variantAttributes": [{"key": "Scent Name", "value": "Lavender"}],
        "variantDetails": [
            {"asin": "B0SCENT001", "name": "Lavender", "price": None},
            {"asin": "B0SCENT002", "name": "Vanilla", "price": None},
        ],
    }]))
    p = client.fetch_product_detail("B0SCENT001")
    assert len(p.variants) == 2
    # "Scent Name" → "scent" (no canonical match, " name" stripped)
    assert p.variants[0].options == {"scent": "Lavender"}
    assert p.variants[1].options == {"scent": "Vanilla"}
