import os
from config import Settings

def test_settings_loads_from_env(monkeypatch):
    monkeypatch.setenv("SHOPIFY_STORE_DOMAIN", "test.myshopify.com")
    monkeypatch.setenv("SHOPIFY_CLIENT_ID", "test_client_id")
    monkeypatch.setenv("SHOPIFY_CLIENT_SECRET", "test_client_secret")
    monkeypatch.setenv("APIFY_TOKEN", "apify_test")
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    monkeypatch.setenv("DASHBOARD_PASS", "pw")
    s = Settings(_env_file=None)
    assert s.shopify_store_domain == "test.myshopify.com"
    assert s.price_markup_percent == 30
    assert s.products_per_run == 10
    assert s.scrape_buffer == 30
    assert s.default_inventory == 100
    assert s.port == 8090

def test_settings_markup_multiplier():
    s = Settings(
        shopify_store_domain="x", shopify_client_id="x", shopify_client_secret="x",
        apify_token="x", openai_api_key="x",
        dashboard_pass="x", price_markup_percent=25,
        _env_file=None,
    )
    assert s.markup_multiplier() == 1.25
