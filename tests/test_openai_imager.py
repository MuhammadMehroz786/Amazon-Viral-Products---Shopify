from pathlib import Path
from unittest.mock import MagicMock, patch
import base64
import pytest
from pipeline.apify_client import ApifyProduct
from pipeline.openai_imager import OpenAIImager, GeneratedImages


@pytest.fixture
def sample_product_no_images():
    return ApifyProduct(
        asin="B000AAA111", title="Cool Widget Pro", brand="Acme",
        categories=["Electronics", "Widgets"],
        price_amount=49.99, price_currency="USD",
        features=[], description=None,
        images=[], variants=[],
    )


@pytest.fixture
def sample_product_with_image():
    return ApifyProduct(
        asin="B000AAA222", title="Cool Widget Pro", brand="Acme",
        categories=["Electronics", "Widgets"],
        price_amount=49.99, price_currency="USD",
        features=[], description=None,
        images=["https://example.com/ref.jpg"], variants=[],
    )


@patch("pipeline.openai_imager.OpenAI")
def test_generate_text_only_writes_two_images(mock_openai_cls, tmp_path, sample_product_no_images):
    fake_client = MagicMock()
    mock_openai_cls.return_value = fake_client

    hero_b64 = base64.b64encode(b"\x89PNG_BYTES_HERO").decode()
    life_b64 = base64.b64encode(b"\x89PNG_BYTES_LIFE").decode()
    fake_client.images.generate.side_effect = [
        MagicMock(data=[MagicMock(b64_json=hero_b64)]),
        MagicMock(data=[MagicMock(b64_json=life_b64)]),
    ]

    imager = OpenAIImager(api_key="sk-test", model="gpt-image-1", output_dir=tmp_path)
    result = imager.generate(sample_product_no_images)

    assert isinstance(result, GeneratedImages)
    assert result.hero_path is not None
    assert result.lifestyle_path is not None
    assert result.hero_path.read_bytes() == b"\x89PNG_BYTES_HERO"
    assert result.lifestyle_path.read_bytes() == b"\x89PNG_BYTES_LIFE"
    # No reference image — must use generate, not edit
    assert fake_client.images.generate.call_count == 2
    fake_client.images.edit.assert_not_called()


@patch("pipeline.openai_imager.httpx.get")
@patch("pipeline.openai_imager.OpenAI")
def test_generate_with_reference_uses_edit(mock_openai_cls, mock_httpx_get, tmp_path, sample_product_with_image):
    fake_client = MagicMock()
    mock_openai_cls.return_value = fake_client

    # Mock reference image download
    mock_httpx_get.return_value = MagicMock(
        content=b"\x89PNG_REF_BYTES",
        status_code=200,
        raise_for_status=lambda: None,
    )

    hero_b64 = base64.b64encode(b"\x89PNG_BYTES_HERO").decode()
    life_b64 = base64.b64encode(b"\x89PNG_BYTES_LIFE").decode()
    fake_client.images.edit.side_effect = [
        MagicMock(data=[MagicMock(b64_json=hero_b64)]),
        MagicMock(data=[MagicMock(b64_json=life_b64)]),
    ]

    imager = OpenAIImager(api_key="sk-test", model="gpt-image-1", output_dir=tmp_path)
    result = imager.generate(sample_product_with_image)

    assert isinstance(result, GeneratedImages)
    assert result.hero_path is not None
    assert result.lifestyle_path is not None
    assert result.hero_path.read_bytes() == b"\x89PNG_BYTES_HERO"
    assert result.lifestyle_path.read_bytes() == b"\x89PNG_BYTES_LIFE"
    # Has reference image — must use edit, not generate
    assert fake_client.images.edit.call_count == 2
    fake_client.images.generate.assert_not_called()


@patch("pipeline.openai_imager.OpenAI")
def test_generate_returns_none_paths_on_failure(mock_openai_cls, tmp_path, sample_product_no_images):
    fake_client = MagicMock()
    mock_openai_cls.return_value = fake_client
    fake_client.images.generate.side_effect = RuntimeError("api boom")

    imager = OpenAIImager(api_key="sk-test", model="gpt-image-1", output_dir=tmp_path)
    result = imager.generate(sample_product_no_images)

    assert result.hero_path is None
    assert result.lifestyle_path is None
