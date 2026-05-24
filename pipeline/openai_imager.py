from __future__ import annotations
from dataclasses import dataclass
from pathlib import Path
from typing import Optional
import base64
import io
import logging
import re
import httpx
from openai import OpenAI

from pipeline.apify_client import ApifyProduct

log = logging.getLogger(__name__)


@dataclass
class GeneratedImages:
    hero_path: Optional[Path]
    lifestyle_path: Optional[Path]


_CATEGORY_CONTEXT = {
    "kitchen": "modern kitchen",
    "home": "stylish modern living room",
    "electronics": "minimal desk setup",
    "beauty": "soft-lit bathroom shelf",
    "sports": "outdoor park",
    "toys": "bright child's playroom",
    "office": "clean home office",
    "garden": "sunlit garden",
}


def _lifestyle_context(categories: list[str]) -> str:
    joined = " ".join(categories).lower()
    for k, v in _CATEGORY_CONTEXT.items():
        if k in joined:
            return v
    return "clean modern lifestyle setting"


_IMG_MODEL_NUM_RE = re.compile(r"\b[A-Z]{2,}[A-Z0-9-]*\d[A-Z0-9-]*\b")


def _generic_title(p: ApifyProduct) -> str:
    """Build a brand-free, model-free short product descriptor for image prompts.
    Strips the brand string (case-insensitive) and any model-number patterns."""
    raw = (p.title or "the product").split(",")[0]
    if p.brand:
        raw = re.sub(re.escape(p.brand), "", raw, flags=re.IGNORECASE)
    raw = _IMG_MODEL_NUM_RE.sub("", raw)
    raw = re.sub(r"\s{2,}", " ", raw).strip(" -")
    return raw[:80] or "the product"


# Anti-brand suffix applied to every generation prompt. Repeated because gpt-image-1
# tends to copy brand logos/text it sees in the reference image otherwise.
_BRAND_FREE_RULES = (
    " IMPORTANT: the rendered product must have NO brand logos, NO model numbers, "
    "NO printed text, NO trademark badges, NO embossed manufacturer marks. If the "
    "reference image shows a logo on the product, remove it from the generated image. "
    "The product must look entirely generic and unbranded."
)


def _hero_prompt(p: ApifyProduct) -> str:
    return (f"Studio product photograph of an unbranded {_generic_title(p)}, "
            f"pure white background, soft contact shadow, centered, 1:1 ratio, "
            f"2000x2000, e-commerce hero image."
            + _BRAND_FREE_RULES)


def _lifestyle_prompt(p: ApifyProduct) -> str:
    ctx = _lifestyle_context(p.categories)
    return (f"An unbranded {_generic_title(p)} being used naturally in a {ctx}, "
            f"natural lighting, lifestyle photograph, 1:1 ratio, 2000x2000."
            + _BRAND_FREE_RULES)


class OpenAIImager:
    def __init__(self, *, api_key: str, model: str, output_dir: Path):
        self._client = OpenAI(api_key=api_key)
        self.model_name = model
        self.output_dir = Path(output_dir)
        self.output_dir.mkdir(parents=True, exist_ok=True)

    def _fetch_reference(self, url: str) -> Optional[bytes]:
        try:
            r = httpx.get(url, timeout=30.0)
            r.raise_for_status()
            return r.content
        except Exception as e:
            log.warning("reference image fetch failed for %s: %s", url, e)
            return None

    def _generate_one(self, prompt: str, reference_bytes: Optional[bytes],
                      out_path: Path) -> Optional[Path]:
        try:
            if reference_bytes:
                # OpenAI's SDK uses the filename to infer the mime type and rejects
                # `application/octet-stream`. Pass a 3-tuple (filename, fileobj, mime)
                # so the API gets an explicit `image/jpeg`.
                resp = self._client.images.edit(
                    model=self.model_name,
                    image=("reference.jpg", io.BytesIO(reference_bytes), "image/jpeg"),
                    prompt=prompt,
                    size="1024x1024",
                    n=1,
                )
            else:
                resp = self._client.images.generate(
                    model=self.model_name,
                    prompt=prompt,
                    size="1024x1024",
                    n=1,
                )
            data = base64.b64decode(resp.data[0].b64_json)
            out_path.write_bytes(data)
            return out_path
        except Exception as e:
            log.warning("openai image generation failed for %s: %s", out_path.name, e)
            return None

    def generate(self, product: ApifyProduct) -> GeneratedImages:
        ref = self._fetch_reference(product.images[0]) if product.images else None
        hero_path = self.output_dir / f"{product.asin}_hero.png"
        life_path = self.output_dir / f"{product.asin}_lifestyle.png"
        hero = self._generate_one(_hero_prompt(product), ref, hero_path)
        life = self._generate_one(_lifestyle_prompt(product), ref, life_path)
        return GeneratedImages(hero_path=hero, lifestyle_path=life)
