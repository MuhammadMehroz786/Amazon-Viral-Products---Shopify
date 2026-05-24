from unittest.mock import MagicMock, patch
import pytest
from pipeline.apify_client import ApifyProduct, ApifyVariant
from pipeline.openai_writer import OpenAIWriter, ProductCopy


@pytest.fixture
def sample_product():
    return ApifyProduct(
        asin="B000AAA111", title="Cool Widget Pro", brand="Acme",
        categories=["Electronics", "Widgets"],
        price_amount=49.99, price_currency="USD",
        features=["Fast", "Quiet"], description="A great widget.",
        images=["https://x/y.jpg"],
        variants=[ApifyVariant(asin="x", price=49.99, options={"color": "Red"})],
    )


def test_generate_copy_returns_product_copy(sample_product):
    fake_copy = ProductCopy(
        title="Cool Widget Pro — Fast Quiet Lightweight",
        description_html="<h2>Why it's great</h2><p>...</p>",
        bullet_features=["Fast", "Quiet", "Light", "Compact", "Durable"],
        seo_title="Cool Widget Pro | Fast & Quiet Widget",
        seo_description="Discover the Cool Widget Pro — fast, quiet, durable.",
        tags=["widget", "electronics", "acme", "compact", "quiet"],
        product_type="Widget",
    )

    fake_completion = MagicMock()
    fake_completion.choices = [MagicMock(message=MagicMock(parsed=fake_copy))]
    fake_client = MagicMock()
    fake_client.beta.chat.completions.parse.return_value = fake_completion

    with patch("pipeline.openai_writer.OpenAI", return_value=fake_client):
        w = OpenAIWriter(api_key="sk-test", model="gpt-4o-mini")
        result = w.generate_copy(sample_product)

    assert result == fake_copy
    args, kwargs = fake_client.beta.chat.completions.parse.call_args
    assert kwargs["model"] == "gpt-4o-mini"
    assert kwargs["response_format"] is ProductCopy
    # Prompt must mention the title and forbid Amazon references
    user_msg = kwargs["messages"][-1]["content"]
    assert "Cool Widget Pro" in user_msg


def test_generate_copy_raises_on_refusal(sample_product):
    """OpenAI refusal / parse failure must raise, not silently return None."""
    refused_message = MagicMock()
    refused_message.parsed = None
    refused_message.refusal = "I cannot generate marketing copy for prohibited products."
    fake_completion = MagicMock()
    fake_completion.choices = [MagicMock(message=refused_message)]
    fake_client = MagicMock()
    fake_client.beta.chat.completions.parse.return_value = fake_completion

    with patch("pipeline.openai_writer.OpenAI", return_value=fake_client):
        w = OpenAIWriter(api_key="sk-test", model="gpt-4o-mini")
        with pytest.raises(ValueError, match="no parsed content"):
            w.generate_copy(sample_product)
