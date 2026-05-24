from __future__ import annotations
from dataclasses import dataclass
from typing import Optional
from pipeline.apify_client import ApifyProduct, BestsellerCandidate


@dataclass
class ScoredCandidate:
    candidate: BestsellerCandidate
    product: ApifyProduct
    score: int  # lower = better (driven by BSR rank)


def is_blocked_brand(product: ApifyProduct, blocked_brands: list[str]) -> bool:
    if not product.brand:
        return False
    brand_lower = product.brand.lower()
    return any(b.lower() == brand_lower for b in blocked_brands)


def is_blocked_category(product: ApifyProduct,
                        blocked_keywords: list[str]) -> bool:
    cats_joined = " ".join(product.categories or []).lower()
    return any(kw.lower() in cats_joined for kw in blocked_keywords)


def passes_review_floor(product: ApifyProduct, min_reviews: int) -> bool:
    """Passes if reviews >= min_reviews. If reviews unknown (None), PASS
    (we don't reject for missing data — Amazon actor may not return it)."""
    if product.reviews_count is None:
        return True
    return product.reviews_count >= min_reviews


def score(candidate: BestsellerCandidate) -> int:
    """Lower is better. BSR rank is our primary signal."""
    return candidate.rank


def filter_and_rank(
    candidates_with_details: list[tuple[BestsellerCandidate, ApifyProduct]],
    *,
    blocked_brands: list[str],
    blocked_category_keywords: list[str],
    min_reviews: int,
    top_n: int,
) -> list[ScoredCandidate]:
    """Apply all filters, score what's left, return sorted top N."""
    scored: list[ScoredCandidate] = []
    for cand, prod in candidates_with_details:
        if is_blocked_brand(prod, blocked_brands):
            continue
        if is_blocked_category(prod, blocked_category_keywords):
            continue
        if not passes_review_floor(prod, min_reviews):
            continue
        scored.append(ScoredCandidate(candidate=cand, product=prod,
                                      score=score(cand)))
    scored.sort(key=lambda s: s.score)
    return scored[:top_n]
