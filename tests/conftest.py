from pathlib import Path
import pytest
from config import Settings


@pytest.fixture
def settings(tmp_path, monkeypatch):
    """Fully-populated Settings safe for tests."""
    monkeypatch.chdir(tmp_path)
    return Settings(
        shopify_store_domain="test.myshopify.com",
        shopify_client_id="test_client_id",
        shopify_client_secret="test_client_secret",
        apify_token="apify_test",
        openai_api_key="sk-test",
        dashboard_pass="pw",
        _env_file=None,
    )


@pytest.fixture
def tmp_db_path(tmp_path) -> Path:
    return tmp_path / "data.db"
