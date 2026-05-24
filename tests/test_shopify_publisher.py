from pathlib import Path
import httpx, respx, pytest
from pipeline.apify_client import ApifyProduct, ApifyVariant
from pipeline.openai_writer import ProductCopy
from pipeline.openai_imager import GeneratedImages
from pipeline.shopify_publisher import ShopifyPublisher, ShopifyError


def _publisher(settings):
    return ShopifyPublisher(
        store_domain=settings.shopify_store_domain,
        client_id=settings.shopify_client_id,
        client_secret=settings.shopify_client_secret,
        api_version=settings.shopify_api_version,
        default_inventory=settings.default_inventory,
        markup_multiplier=settings.markup_multiplier(),
    )


@pytest.fixture
def sample(tmp_path):
    p = ApifyProduct(
        asin="B000AAA111", title="Widget", brand="Acme",
        categories=["Electronics", "Widgets"],
        price_amount=10.00, price_currency="USD",
        features=["Fast"], description="x", images=["https://x/y.jpg"],
        variants=[
            ApifyVariant(asin="v1", price=10.00, options={"color": "Red", "size": "M"}),
            ApifyVariant(asin="v2", price=10.00, options={"color": "Blue", "size": "M"}),
        ],
    )
    copy = ProductCopy(
        title="Acme Widget — Fast", description_html="<p>x</p>",
        bullet_features=["A", "B", "C"], seo_title="Acme Widget",
        seo_description="A fast widget.", tags=["widget", "acme", "fast"],
        product_type="Widget",
    )
    hero = tmp_path / "hero.png"; hero.write_bytes(b"\x89PNG_HERO")
    life = tmp_path / "life.png"; life.write_bytes(b"\x89PNG_LIFE")
    images = GeneratedImages(hero_path=hero, lifestyle_path=life)
    return p, copy, images


@respx.mock
def test_publish_makes_expected_graphql_calls(settings, sample):
    p, copy, images = sample
    token_url = f"https://{settings.shopify_store_domain}/admin/oauth/access_token"
    respx.post(token_url).mock(return_value=httpx.Response(200, json={
        "access_token": "shpat_minted",
        "scope": "write_products,write_inventory,write_files,read_publications,write_publications",
        "expires_in": 86400,
    }))
    gql_url = f"https://{settings.shopify_store_domain}/admin/api/{settings.shopify_api_version}/graphql.json"

    # Sequence of responses keyed by the mutation name found in the request body
    def handler(request):
        body = request.content.decode()
        if "locations(first" in body:
            return httpx.Response(200, json={"data": {"locations": {"edges": [
                {"node": {"id": "gid://shopify/Location/1", "name": "Shop", "isActive": True}}
            ]}}})
        if "collections(first" in body:  # find-or-create lookup: report none found
            return httpx.Response(200, json={"data": {"collections": {"edges": []}}})
        if "collectionCreate" in body:
            return httpx.Response(200, json={"data": {"collectionCreate": {
                "collection": {"id": "gid://shopify/Collection/77"},
                "userErrors": []}}})
        if "collectionAddProducts" in body:
            return httpx.Response(200, json={"data": {"collectionAddProducts": {
                "userErrors": []}}})
        if "mutation productUpdate" in body:  # DRAFT -> ACTIVE flip
            return httpx.Response(200, json={"data": {"productUpdate": {
                "product": {"id": "gid://shopify/Product/1", "status": "ACTIVE"},
                "userErrors": []}}})
        if "mutation productCreate(" in body:
            return httpx.Response(200, json={"data": {"productCreate": {
                "product": {"id": "gid://shopify/Product/1", "handle": "acme-widget"},
                "userErrors": []}}})
        if "productOptionsCreate" in body:
            return httpx.Response(200, json={"data": {"productOptionsCreate": {
                "userErrors": []}}})
        if "productVariantsBulkCreate" in body:
            return httpx.Response(200, json={"data": {"productVariantsBulkCreate": {
                "productVariants": [{"id": "gid://shopify/ProductVariant/11"},
                                     {"id": "gid://shopify/ProductVariant/12"}],
                "userErrors": []}}})
        if "stagedUploadsCreate" in body:
            return httpx.Response(200, json={"data": {"stagedUploadsCreate": {
                "stagedTargets": [{
                    "url": "https://staging.shopifycdn.com/upload",
                    "resourceUrl": "https://staging.shopifycdn.com/resource/x",
                    "parameters": [{"name": "key", "value": "abc"}]}],
                "userErrors": []}}})
        if "productCreateMedia" in body:
            return httpx.Response(200, json={"data": {"productCreateMedia": {
                "media": [{"id": "gid://shopify/Media/m1"}],
                "mediaUserErrors": []}}})
        if "publishablePublish" in body:
            return httpx.Response(200, json={"data": {"publishablePublish": {
                "publishable": {"availablePublicationsCount": {"count": 1}},
                "userErrors": []}}})
        if "publicationsQuery" in body or "publications(first" in body:
            return httpx.Response(200, json={"data": {"publications": {"edges": [
                {"node": {"id": "gid://shopify/Publication/online-store",
                          "name": "Online Store"}}]}}})
        return httpx.Response(200, json={"data": {}})

    respx.post(gql_url).mock(side_effect=handler)
    # Staging URL upload (PUT) — Shopify uses POST with form fields actually, but the
    # publisher uses requests as documented for staged uploads; here we accept POST.
    respx.post("https://staging.shopifycdn.com/upload").mock(
        return_value=httpx.Response(201))

    pub = _publisher(settings)
    result = pub.publish(product=p, copy=copy, images=images)

    assert result.shopify_product_gid == "gid://shopify/Product/1"
    assert result.shopify_handle == "acme-widget"


@respx.mock
def test_publish_raises_on_user_errors(settings, sample):
    p, copy, images = sample
    token_url = f"https://{settings.shopify_store_domain}/admin/oauth/access_token"
    respx.post(token_url).mock(return_value=httpx.Response(200, json={
        "access_token": "shpat_minted",
        "scope": "write_products,write_inventory,write_files,read_publications,write_publications",
        "expires_in": 86400,
    }))
    gql_url = f"https://{settings.shopify_store_domain}/admin/api/{settings.shopify_api_version}/graphql.json"
    respx.post(gql_url).mock(return_value=httpx.Response(200, json={"data": {
        "productCreate": {"product": None,
                          "userErrors": [{"field": ["title"], "message": "is blank"}]}}}))
    pub = _publisher(settings)
    with pytest.raises(ShopifyError):
        pub.publish(product=p, copy=copy, images=images)


@respx.mock
def test_publish_rolls_back_on_partial_failure(settings, sample):
    """If a step after productCreate fails, the draft product is deleted and the
    error propagates — no half-built ACTIVE product is left behind."""
    p, copy, images = sample
    token_url = f"https://{settings.shopify_store_domain}/admin/oauth/access_token"
    respx.post(token_url).mock(return_value=httpx.Response(200, json={
        "access_token": "shpat_minted", "scope": "write_products", "expires_in": 86400,
    }))
    gql_url = f"https://{settings.shopify_store_domain}/admin/api/{settings.shopify_api_version}/graphql.json"
    seen: list[str] = []

    def handler(request):
        body = request.content.decode()
        if "locations(first" in body:
            return httpx.Response(200, json={"data": {"locations": {"edges": [
                {"node": {"id": "gid://shopify/Location/1", "name": "Shop", "isActive": True}}]}}})
        if "mutation productCreate(" in body:
            seen.append("create")
            return httpx.Response(200, json={"data": {"productCreate": {
                "product": {"id": "gid://shopify/Product/5", "handle": "h"},
                "userErrors": []}}})
        if "productOptionsCreate" in body:
            return httpx.Response(200, json={"data": {"productOptionsCreate": {"userErrors": []}}})
        if "productVariantsBulkCreate" in body:  # force the failure here
            seen.append("variants")
            return httpx.Response(200, json={"data": {"productVariantsBulkCreate": {
                "productVariants": [],
                "userErrors": [{"field": ["variants"], "message": "boom"}]}}})
        if "productDelete" in body:
            seen.append("delete")
            return httpx.Response(200, json={"data": {"productDelete": {
                "deletedProductId": "gid://shopify/Product/5", "userErrors": []}}})
        return httpx.Response(200, json={"data": {}})

    respx.post(gql_url).mock(side_effect=handler)
    pub = _publisher(settings)
    with pytest.raises(ShopifyError):
        pub.publish(product=p, copy=copy, images=images)
    # Rollback must have fired, and no activation should have occurred.
    assert "delete" in seen
    assert "activate" not in seen


def test_variant_price_applies_markup(settings, sample):
    p, copy, images = sample
    pub = _publisher(settings)  # markup defaults 30% -> 1.30
    pub._location_id = "gid://shopify/Location/1"  # bypass the live location query
    inputs = pub._build_variant_inputs(p, option_names=["Color", "Size"])
    assert inputs[0]["price"] == "13.00"
    assert inputs[0]["optionValues"] == [{"optionName": "Color", "name": "Red"},
                                          {"optionName": "Size", "name": "M"}]
    # inventoryQuantities must be set with our location + default_inventory (100)
    assert inputs[0]["inventoryQuantities"] == [
        {"locationId": "gid://shopify/Location/1", "availableQuantity": 100}
    ]
    # SKU is under inventoryItem
    assert inputs[0]["inventoryItem"]["sku"] == "B000AAA111-v1"


@respx.mock
def test_publish_no_variants_updates_default_variant(settings, tmp_path):
    """Products with no Amazon variants must still get our price on the
    auto-created default variant."""
    p = ApifyProduct(
        asin="B000NOVAR", title="Single Widget", brand="Acme",
        categories=["Electronics"], price_amount=20.00, price_currency="USD",
        features=[], description="x", images=[], variants=[],  # no variants
    )
    copy = ProductCopy(
        title="Single Widget", description_html="<p>x</p>",
        bullet_features=["A", "B", "C"], seo_title="Single Widget",
        seo_description="A widget.", tags=["widget", "single", "novariant"], product_type="Widget",
    )
    images = GeneratedImages(hero_path=None, lifestyle_path=None)

    token_url = f"https://{settings.shopify_store_domain}/admin/oauth/access_token"
    respx.post(token_url).mock(return_value=httpx.Response(200, json={
        "access_token": "shpat_minted",
        "scope": "write_products,write_inventory,write_files,read_publications,write_publications",
        "expires_in": 86400,
    }))
    gql_url = f"https://{settings.shopify_store_domain}/admin/api/{settings.shopify_api_version}/graphql.json"
    seen: list[str] = []

    def handler(request):
        body = request.content.decode()
        if "locations(first" in body:
            return httpx.Response(200, json={"data": {"locations": {"edges": [
                {"node": {"id": "gid://shopify/Location/1", "name": "Shop", "isActive": True}}
            ]}}})
        if "collections(first" in body:
            return httpx.Response(200, json={"data": {"collections": {"edges": []}}})
        if "collectionCreate" in body:
            return httpx.Response(200, json={"data": {"collectionCreate": {
                "collection": {"id": "gid://shopify/Collection/77"}, "userErrors": []}}})
        if "collectionAddProducts" in body:
            return httpx.Response(200, json={"data": {"collectionAddProducts": {
                "userErrors": []}}})
        if "mutation productUpdate" in body:  # DRAFT -> ACTIVE flip
            seen.append("activate")
            return httpx.Response(200, json={"data": {"productUpdate": {
                "product": {"id": "gid://shopify/Product/9", "status": "ACTIVE"},
                "userErrors": []}}})
        if "mutation productCreate(" in body:
            seen.append("create")
            return httpx.Response(200, json={"data": {"productCreate": {
                "product": {"id": "gid://shopify/Product/9", "handle": "single-widget"},
                "userErrors": []}}})
        if "getDefault" in body or "product(id:" in body:
            seen.append("getDefault")
            return httpx.Response(200, json={"data": {"product": {
                "variants": {"edges": [{"node": {
                    "id": "gid://shopify/ProductVariant/99",
                    "inventoryItem": {"id": "gid://shopify/InventoryItem/42"},
                }}]}}}})
        if "inventorySetQuantities" in body:
            seen.append("inventory")
            return httpx.Response(200, json={"data": {"inventorySetQuantities": {
                "userErrors": []}}})
        if "productVariantsBulkUpdate" in body:
            seen.append("update")
            return httpx.Response(200, json={"data": {"productVariantsBulkUpdate": {
                "userErrors": []}}})
        if "publicationsQuery" in body or "publications(first" in body:
            return httpx.Response(200, json={"data": {"publications": {"edges": []}}})
        return httpx.Response(200, json={"data": {}})

    respx.post(gql_url).mock(side_effect=handler)
    pub = _publisher(settings)
    pub.publish(product=p, copy=copy, images=images)
    assert "create" in seen and "getDefault" in seen and "update" in seen and "inventory" in seen
    # Product must be promoted DRAFT -> ACTIVE only after the build steps.
    assert "activate" in seen
    assert seen.index("create") < seen.index("activate")


@respx.mock
def test_token_minted_on_first_call(settings, sample):
    p, copy, images = sample
    token_url = f"https://{settings.shopify_store_domain}/admin/oauth/access_token"
    mint = respx.post(token_url).mock(return_value=httpx.Response(200, json={
        "access_token": "shpat_minted", "scope": "write_products", "expires_in": 86400,
    }))
    gql_url = f"https://{settings.shopify_store_domain}/admin/api/{settings.shopify_api_version}/graphql.json"
    respx.post(gql_url).mock(return_value=httpx.Response(200, json={"data": {
        "productCreate": {"product": {"id": "gid://x/1", "handle": "h"}, "userErrors": []}
    }}))
    pub = _publisher(settings)
    # Token not minted at init
    assert pub._token is None
    # First _gql call mints it
    pub._gql("query { foo }", {})
    assert mint.called
    assert pub._token == "shpat_minted"


@respx.mock
def test_token_refreshed_on_401(settings, sample):
    token_url = f"https://{settings.shopify_store_domain}/admin/oauth/access_token"
    # Two mint calls expected: initial + after 401
    mint = respx.post(token_url).mock(side_effect=[
        httpx.Response(200, json={"access_token": "shpat_old", "scope": "x", "expires_in": 86400}),
        httpx.Response(200, json={"access_token": "shpat_new", "scope": "x", "expires_in": 86400}),
    ])
    gql_url = f"https://{settings.shopify_store_domain}/admin/api/{settings.shopify_api_version}/graphql.json"
    respx.post(gql_url).mock(side_effect=[
        httpx.Response(401, text="unauthorized"),
        httpx.Response(200, json={"data": {"foo": "bar"}}),
    ])
    pub = _publisher(settings)
    result = pub._gql("query { foo }", {})
    assert result == {"foo": "bar"}
    assert mint.call_count == 2
    assert pub._token == "shpat_new"


@respx.mock
def test_token_mint_failure_raises(settings):
    token_url = f"https://{settings.shopify_store_domain}/admin/oauth/access_token"
    respx.post(token_url).mock(return_value=httpx.Response(401, text="invalid_client"))
    pub = _publisher(settings)
    with pytest.raises(ShopifyError, match="token mint failed 401"):
        pub._gql("query { foo }", {})
