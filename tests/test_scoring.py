import pytest
from pipeline.apify_client import ApifyProduct, ApifyVariant, BestsellerCandidate
from pipeline.scoring import (
    is_blocked_brand, is_blocked_category, passes_review_floor,
    filter_and_rank, ScoredCandidate,
)


def _product(brand="Acme", categories=None, reviews=500, asin="B1") -> ApifyProduct:
    return ApifyProduct(
        asin=asin, title=f"P {asin}", brand=brand,
        categories=categories or ["Home & Kitchen"], price_amount=10.0,
        price_currency="GBP", features=[], description=None, images=[],
        variants=[], reviews_count=reviews,
    )


def test_brand_blocklist_case_insensitive():
    assert is_blocked_brand(_product(brand="apple"), ["Apple"]) is True
    assert is_blocked_brand(_product(brand="Acme"), ["Apple"]) is False
    assert is_blocked_brand(_product(brand=None), ["Apple"]) is False


def test_category_blocklist_substring():
    p = _product(categories=["Electronics", "Headphones"])
    assert is_blocked_category(p, ["Headphones"]) is True
    assert is_blocked_category(p, ["Books"]) is False


def test_review_floor():
    assert passes_review_floor(_product(reviews=99), 100) is False
    assert passes_review_floor(_product(reviews=100), 100) is True
    assert passes_review_floor(_product(reviews=None), 100) is True  # unknown passes


def test_filter_and_rank_drops_blocked_then_sorts():
    apple = (BestsellerCandidate("A1", 1, "u"), _product(brand="Apple", asin="A1"))
    cheap = (BestsellerCandidate("A2", 5, "u"), _product(brand="Acme", asin="A2"))
    pricier = (BestsellerCandidate("A3", 2, "u"), _product(brand="Acme", asin="A3"))
    out = filter_and_rank(
        [apple, cheap, pricier],
        blocked_brands=["Apple"],
        blocked_category_keywords=[],
        min_reviews=100,
        top_n=10,
    )
    assert [s.candidate.asin for s in out] == ["A3", "A2"]  # A3 has lower rank (2 < 5)


def test_filter_and_rank_respects_top_n():
    items = [(BestsellerCandidate(f"A{i}", i, "u"),
              _product(asin=f"A{i}")) for i in range(1, 21)]
    out = filter_and_rank(items, blocked_brands=[], blocked_category_keywords=[],
                          min_reviews=100, top_n=5)
    assert len(out) == 5
    assert [s.candidate.asin for s in out] == [f"A{i}" for i in range(1, 6)]


def test_filter_and_rank_drops_low_reviews():
    items = [
        (BestsellerCandidate("A1", 1, "u"), _product(asin="A1", reviews=50)),
        (BestsellerCandidate("A2", 2, "u"), _product(asin="A2", reviews=500)),
    ]
    out = filter_and_rank(items, blocked_brands=[], blocked_category_keywords=[],
                          min_reviews=100, top_n=10)
    assert [s.candidate.asin for s in out] == ["A2"]
