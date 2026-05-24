from __future__ import annotations
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Optional
import httpx

from pipeline.apify_client import ApifyProduct
from pipeline.openai_writer import ProductCopy
from pipeline.openai_imager import GeneratedImages


class ShopifyError(Exception):
    pass


@dataclass
class PublishResult:
    shopify_product_gid: str
    shopify_handle: Optional[str]


_OPTION_LABELS = {"color": "Color", "size": "Size", "style": "Style",
                  "pattern": "Pattern", "material": "Material", "flavor": "Flavor"}


class ShopifyPublisher:
    SHOPIFY_VARIANT_LIMIT = 100

    def __init__(self, *, store_domain: str, client_id: str, client_secret: str,
                 api_version: str, default_inventory: int, markup_multiplier: float,
                 timeout: float = 60.0):
        self.store_domain = store_domain
        self.client_id = client_id
        self.client_secret = client_secret
        self.api_version = api_version
        self.default_inventory = default_inventory
        self.markup_multiplier = markup_multiplier
        self.timeout = timeout
        self._token: Optional[str] = None
        self._token_expires_at: float = 0.0  # unix epoch
        self._location_id: Optional[str] = None  # cached after first call

    # --- token management ---
    def _mint_token(self) -> None:
        """Mint a fresh access token via client_credentials grant."""
        url = f"https://{self.store_domain}/admin/oauth/access_token"
        try:
            r = httpx.post(url, data={
                "grant_type": "client_credentials",
                "client_id": self.client_id,
                "client_secret": self.client_secret,
            }, timeout=self.timeout)
        except httpx.HTTPError as e:
            raise ShopifyError(f"token mint http error: {e}") from e
        if r.status_code >= 400:
            raise ShopifyError(f"token mint failed {r.status_code}: {r.text[:300]}")
        body = r.json()
        self._token = body["access_token"]
        # Refresh 60s before actual expiry as a safety margin
        self._token_expires_at = time.time() + int(body.get("expires_in", 86400)) - 60

    def _ensure_token(self, *, force: bool = False) -> str:
        """Return a valid token, minting/refreshing if needed."""
        if force or self._token is None or time.time() >= self._token_expires_at:
            self._mint_token()
        return self._token  # type: ignore[return-value]

    # --- low level ---
    def _gql(self, query: str, variables: dict) -> dict:
        url = f"https://{self.store_domain}/admin/api/{self.api_version}/graphql.json"
        body_json = {"query": query, "variables": variables}

        def _do_post(token: str) -> httpx.Response:
            headers = {"X-Shopify-Access-Token": token, "Content-Type": "application/json"}
            try:
                return httpx.post(url, headers=headers, json=body_json, timeout=self.timeout)
            except httpx.HTTPError as e:
                raise ShopifyError(f"http error: {e}") from e

        token = self._ensure_token()
        r = _do_post(token)
        if r.status_code == 401:
            # Token may have been revoked or expired between mint and use; refresh and retry once.
            token = self._ensure_token(force=True)
            r = _do_post(token)
        if r.status_code >= 400:
            raise ShopifyError(f"shopify {r.status_code}: {r.text[:300]}")
        body = r.json()
        if "errors" in body:
            raise ShopifyError(f"graphql errors: {body['errors']}")
        return body["data"]

    def _check_user_errors(self, payload: dict, key: str) -> None:
        errs = (payload.get(key, {}) or {}).get("userErrors") or []
        if errs:
            raise ShopifyError(f"{key} userErrors: {errs}")

    def _primary_location_id(self) -> Optional[str]:
        """Query Shopify for the primary location once, cache it.
        Returns None if the app is missing `read_locations` scope (graceful
        degradation: inventory stays at 0 but publishing still works)."""
        if self._location_id is not None:
            return self._location_id
        q = """query { locations(first: 5, includeInactive: false) {
            edges { node { id name isActive } } } }"""
        try:
            data = self._gql(q, {})
        except ShopifyError as e:
            if "ACCESS_DENIED" in str(e) or "Access denied" in str(e):
                # Cache the negative result as a sentinel so we don't re-query every variant.
                self._location_id = ""  # falsy but not None
                return None
            raise
        edges = (data.get("locations") or {}).get("edges") or []
        if not edges:
            self._location_id = ""
            return None
        # Prefer first active location
        for e in edges:
            n = e["node"]
            if n.get("isActive"):
                self._location_id = n["id"]
                return self._location_id
        self._location_id = edges[0]["node"]["id"]
        return self._location_id

    # --- inputs ---
    def _option_names(self, product: ApifyProduct) -> list[str]:
        keys: list[str] = []
        for v in product.variants:
            for k in v.options:
                if k not in keys:
                    keys.append(k)
        return [_OPTION_LABELS.get(k, k.title()) for k in keys]

    def _build_options_with_values(self, product: ApifyProduct) -> list[dict]:
        """Build the productOptionsCreate input: per option axis, declare all
        unique values present across the product's variants. Order preserved."""
        # Collect option keys in first-seen order
        ordered_keys: list[str] = []
        for v in product.variants:
            for k in v.options:
                if k not in ordered_keys:
                    ordered_keys.append(k)
        # For each key, collect unique values in first-seen order
        out: list[dict] = []
        for k in ordered_keys:
            seen: list[str] = []
            for v in product.variants:
                val = v.options.get(k)
                if val and val not in seen:
                    seen.append(val)
            if seen:
                out.append({
                    "name": _OPTION_LABELS.get(k, k.title()),
                    "values": [{"name": val} for val in seen],
                })
        return out

    def _build_variant_inputs(self, product: ApifyProduct,
                              option_names: list[str]) -> list[dict]:
        # Map keys (lowercase) -> option label (display name) preserving order
        ordered_keys: list[str] = []
        for v in product.variants:
            for k in v.options:
                if k not in ordered_keys:
                    ordered_keys.append(k)
        label_for = {k: _OPTION_LABELS.get(k, k.title()) for k in ordered_keys}

        base_price = product.price_amount or 0.0
        location_id = self._primary_location_id()
        out: list[dict] = []
        for v in product.variants[: self.SHOPIFY_VARIANT_LIMIT]:
            unit_price = (v.price if v.price is not None else base_price) * self.markup_multiplier
            # Shopify ProductVariantsBulkInput: sku lives under inventoryItem,
            # not as a top-level field.
            variant: dict = {
                "price": f"{unit_price:.2f}",
                "inventoryItem": {"sku": f"{product.asin}-{v.asin}" if v.asin else product.asin},
                "optionValues": [{"optionName": label_for[k], "name": v.options[k]}
                                  for k in ordered_keys if k in v.options],
            }
            if location_id:
                variant["inventoryQuantities"] = [
                    {"locationId": location_id, "availableQuantity": self.default_inventory}
                ]
            out.append(variant)
        return out

    # --- mutations ---
    def _product_create(self, copy: ProductCopy, vendor: str) -> tuple[str, Optional[str]]:
        q = """mutation productCreate($input: ProductInput!) {
            productCreate(input: $input) {
                product { id handle }
                userErrors { field message }
            }
        }"""
        input_ = {
            "title": copy.title,
            "descriptionHtml": copy.description_html,
            "vendor": vendor,
            "productType": copy.product_type,
            "status": "ACTIVE",
            "tags": copy.tags,
            "seo": {"title": copy.seo_title, "description": copy.seo_description},
        }
        data = self._gql(q, {"input": input_})
        self._check_user_errors(data, "productCreate")
        prod = data["productCreate"]["product"]
        return prod["id"], prod.get("handle")

    def _options_create(self, product_gid: str, options: list[dict]) -> None:
        """Create product options on a Shopify product.
        `options` is a list of {"name": "Size", "values": [{"name": "S"}, {"name": "M"}]}.
        Shopify requires each option to declare its values upfront in 2024-04+ API."""
        if not options:
            return
        q = """mutation productOptionsCreate($productId: ID!, $options: [OptionCreateInput!]!) {
            productOptionsCreate(productId: $productId, options: $options) {
                userErrors { field message }
            }
        }"""
        data = self._gql(q, {"productId": product_gid, "options": options})
        self._check_user_errors(data, "productOptionsCreate")

    def _variants_bulk_create(self, product_gid: str, variants: list[dict]) -> None:
        if not variants:
            return
        # `strategy: REMOVE_STANDALONE_VARIANT` tells Shopify to delete the
        # auto-created default variant when adding ours — otherwise the first
        # bulk-created variant collides with it on the option values.
        q = """mutation productVariantsBulkCreate(
            $productId: ID!,
            $variants: [ProductVariantsBulkInput!]!,
            $strategy: ProductVariantsBulkCreateStrategy
        ) {
            productVariantsBulkCreate(productId: $productId, variants: $variants, strategy: $strategy) {
                productVariants { id }
                userErrors { field message }
            }
        }"""
        data = self._gql(q, {
            "productId": product_gid,
            "variants": variants,
            "strategy": "REMOVE_STANDALONE_VARIANT",
        })
        self._check_user_errors(data, "productVariantsBulkCreate")

    def _update_default_variant_price(self, product_gid: str,
                                       product: ApifyProduct) -> None:
        """For products with no variants, set the auto-created default variant's price + inventory."""
        base = (product.price_amount or 0.0) * self.markup_multiplier
        q_get = """query getDefault($id: ID!) {
            product(id: $id) {
                variants(first: 1) { edges { node { id inventoryItem { id } } } }
            }
        }"""
        data = self._gql(q_get, {"id": product_gid})
        edges = ((data.get("product") or {}).get("variants") or {}).get("edges") or []
        if not edges:
            return
        node = edges[0]["node"]
        variant_id = node["id"]
        inventory_item_id = (node.get("inventoryItem") or {}).get("id")
        q_upd = """mutation productVariantsBulkUpdate($productId: ID!, $variants: [ProductVariantsBulkInput!]!) {
            productVariantsBulkUpdate(productId: $productId, variants: $variants) {
                userErrors { field message }
            }
        }"""
        data = self._gql(q_upd, {
            "productId": product_gid,
            "variants": [{"id": variant_id,
                          "price": f"{base:.2f}",
                          "inventoryItem": {"sku": product.asin}}],
        })
        self._check_user_errors(data, "productVariantsBulkUpdate")
        # Set inventory via inventorySetQuantities (separate mutation)
        location_id = self._primary_location_id()
        if location_id and inventory_item_id:
            q_inv = """mutation inventorySetQuantities($input: InventorySetQuantitiesInput!) {
                inventorySetQuantities(input: $input) {
                    userErrors { field message }
                }
            }"""
            data = self._gql(q_inv, {"input": {
                "reason": "correction",
                "name": "available",
                "ignoreCompareQuantity": True,
                "quantities": [{
                    "inventoryItemId": inventory_item_id,
                    "locationId": location_id,
                    "quantity": self.default_inventory,
                }],
            }})
            errs = ((data.get("inventorySetQuantities") or {}).get("userErrors")) or []
            if errs:
                raise ShopifyError(f"inventorySetQuantities userErrors: {errs}")

    def _upload_image(self, path: Path) -> Optional[str]:
        q_stage = """mutation stagedUploadsCreate($input: [StagedUploadInput!]!) {
            stagedUploadsCreate(input: $input) {
                stagedTargets { url resourceUrl parameters { name value } }
                userErrors { field message }
            }
        }"""
        data = self._gql(q_stage, {"input": [{
            "filename": path.name, "mimeType": "image/png",
            "resource": "IMAGE", "httpMethod": "POST",
        }]})
        self._check_user_errors(data, "stagedUploadsCreate")
        target = data["stagedUploadsCreate"]["stagedTargets"][0]
        files = {p["name"]: (None, p["value"]) for p in target["parameters"]}
        files["file"] = (path.name, path.read_bytes(), "image/png")
        try:
            r = httpx.post(target["url"], files=files, timeout=self.timeout)
            if r.status_code >= 400:
                return None
        except httpx.HTTPError:
            return None
        return target["resourceUrl"]

    def _attach_media(self, product_gid: str, resource_urls: list[str]) -> None:
        if not resource_urls:
            return
        q = """mutation productCreateMedia($productId: ID!, $media: [CreateMediaInput!]!) {
            productCreateMedia(productId: $productId, media: $media) {
                media { id }
                mediaUserErrors { field message }
            }
        }"""
        data = self._gql(q, {
            "productId": product_gid,
            "media": [{"originalSource": u, "mediaContentType": "IMAGE"} for u in resource_urls],
        })
        errs = (data.get("productCreateMedia", {}) or {}).get("mediaUserErrors") or []
        if errs:
            raise ShopifyError(f"productCreateMedia errors: {errs}")

    def _online_store_publication_id(self) -> Optional[str]:
        """Return the Online Store publication id, or None if the app is missing
        `read_publications` scope (graceful degradation: product is created in admin
        but not visible on the storefront — add the scope to enable auto-publish)."""
        q = """query publicationsQuery { publications(first: 25) {
            edges { node { id name } } } }"""
        try:
            data = self._gql(q, {})
        except ShopifyError as e:
            if "ACCESS_DENIED" in str(e) or "Access denied" in str(e) or "publications" in str(e):
                return None
            raise
        for edge in data["publications"]["edges"]:
            if edge["node"]["name"] == "Online Store":
                return edge["node"]["id"]
        return None

    def _publish_to_online_store(self, product_gid: str) -> None:
        pub_id = self._online_store_publication_id()
        if not pub_id:
            return
        q = """mutation publishablePublish($id: ID!, $input: [PublicationInput!]!) {
            publishablePublish(id: $id, input: $input) {
                publishable { availablePublicationsCount { count } }
                userErrors { field message }
            }
        }"""
        data = self._gql(q, {"id": product_gid, "input": [{"publicationId": pub_id}]})
        self._check_user_errors(data, "publishablePublish")

    # --- orchestration ---
    def publish(self, *, product: ApifyProduct, copy: ProductCopy,
                images: GeneratedImages) -> PublishResult:
        # NOTE (v1 limitation): no rollback on partial failure. If productCreate
        # succeeds but a later step raises, the product is left in Shopify in a broken
        # ACTIVE state (missing variants or wrong price). The orchestrator records the
        # failure in run_events; manual cleanup may be required. A future task should
        # add a productDelete on exception, or move productCreate to status=DRAFT and
        # promote to ACTIVE only after every step succeeds.
        # Vendor is hardcoded to "Generic" so the Amazon brand is never exposed
        # to customers in the Shopify Vendor field, in addition to the brand-free
        # rules enforced on the AI-generated title/description.
        gid, handle = self._product_create(copy, "Generic")

        option_names = self._option_names(product)
        if option_names:
            self._options_create(gid, self._build_options_with_values(product))
            self._variants_bulk_create(
                gid, self._build_variant_inputs(product, option_names))
        else:
            # No Amazon variants: update the auto-created default variant with our price.
            self._update_default_variant_price(gid, product)

        resource_urls: list[str] = []
        for path in (images.hero_path, images.lifestyle_path):
            if path is None:
                continue
            r = self._upload_image(path)
            if r:
                resource_urls.append(r)
        if resource_urls:
            self._attach_media(gid, resource_urls)

        self._publish_to_online_store(gid)
        return PublishResult(shopify_product_gid=gid, shopify_handle=handle)
