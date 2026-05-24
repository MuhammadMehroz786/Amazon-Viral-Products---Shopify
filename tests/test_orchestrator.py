from pathlib import Path
from unittest.mock import MagicMock
import pytest
from db import Database
from models import RunStatus, RunTrigger, EventStatus
from pipeline.apify_client import ApifyProduct, ApifyVariant, BestsellerCandidate
from pipeline.openai_writer import ProductCopy
from pipeline.openai_imager import GeneratedImages
from pipeline.shopify_publisher import PublishResult, ShopifyError
from pipeline.orchestrator import Orchestrator


def _ap(asin: str) -> ApifyProduct:
    return ApifyProduct(
        asin=asin, title=f"P {asin}", brand="Acme",
        categories=["Home & Kitchen"], price_amount=10.0, price_currency="GBP",
        features=[], description=None, images=[],
        variants=[ApifyVariant(asin="v", price=10.0, options={"color": "Red"})],
        reviews_count=500,
    )


def _copy() -> ProductCopy:
    return ProductCopy(title="t", description_html="d",
                       bullet_features=["a", "b", "c"], seo_title="s",
                       seo_description="x", tags=["a", "b", "c"], product_type="T")


@pytest.fixture
def orch(tmp_db_path):
    db = Database(tmp_db_path); db.init_schema()
    apify = MagicMock()
    writer = MagicMock()
    imager = MagicMock()
    pub = MagicMock()
    o = Orchestrator(
        db=db, apify=apify, writer=writer, imager=imager, publisher=pub,
        products_per_run=3, scrape_buffer=10,
        source_urls=["https://x"],
        country_code="GB",
        blocked_brands=[], blocked_category_keywords=[], min_reviews=0,
    )
    return o, db, apify, writer, imager, pub


def test_run_completes_with_three_products(orch):
    o, db, apify, writer, imager, pub = orch
    apify.fetch_bestsellers_pool.return_value = [
        BestsellerCandidate("A1", 1, "u"),
        BestsellerCandidate("A2", 2, "u"),
        BestsellerCandidate("A3", 3, "u"),
    ]
    apify.fetch_product_detail.side_effect = [_ap("A1"), _ap("A2"), _ap("A3")]
    writer.generate_copy.return_value = _copy()
    imager.generate.return_value = GeneratedImages(hero_path=None, lifestyle_path=None)
    pub.publish.side_effect = [
        PublishResult(shopify_product_gid=f"gid://x/{i}", shopify_handle=f"h{i}")
        for i in range(3)
    ]

    run_id = o.run(trigger=RunTrigger.MANUAL)
    run = db.get_run(run_id)
    assert run.status == RunStatus.COMPLETED
    assert run.products_imported == 3


def test_dedup_skips_existing_and_continues(orch):
    o, db, apify, writer, imager, pub = orch
    # Pre-seed A1 as already imported
    rid_seed = db.create_run(trigger=RunTrigger.MANUAL)
    db.insert_product(asin="A1", shopify_product_gid="old", shopify_handle="h",
                      title="t", run_id=rid_seed)
    db.finish_run(rid_seed, status=RunStatus.COMPLETED, products_imported=1)

    apify.fetch_bestsellers_pool.return_value = [
        BestsellerCandidate("A1", 1, "u"),
        BestsellerCandidate("A2", 2, "u"),
        BestsellerCandidate("A3", 3, "u"),
        BestsellerCandidate("A4", 4, "u"),
    ]
    # A1 is deduped before detail fetch, so only A2/A3/A4 need details
    apify.fetch_product_detail.side_effect = [_ap("A2"), _ap("A3"), _ap("A4")]
    writer.generate_copy.return_value = _copy()
    imager.generate.return_value = GeneratedImages(None, None)
    pub.publish.side_effect = [
        PublishResult(shopify_product_gid=f"gid://x/{i}", shopify_handle=f"h{i}")
        for i in range(3)
    ]

    run_id = o.run(trigger=RunTrigger.SCHEDULED)
    run = db.get_run(run_id)
    assert run.products_imported == 3
    events = db.get_events_for_run(run_id)
    # Dedup now fires once at pool level (asin=None) rather than per-ASIN
    assert any(e.step == "dedup" and e.status == EventStatus.SKIPPED for e in events)


def test_failed_product_does_not_abort_run(orch):
    o, db, apify, writer, imager, pub = orch
    # 4 candidates, target=3.  filter_and_rank picks top 3 (A1,A2,A3).
    # A2 fails publish → 2 succeed. Run continues past the failure.
    apify.fetch_bestsellers_pool.return_value = [
        BestsellerCandidate("A1", 1, "u"),
        BestsellerCandidate("A2", 2, "u"),
        BestsellerCandidate("A3", 3, "u"),
        BestsellerCandidate("A4", 4, "u"),
    ]
    apify.fetch_product_detail.side_effect = [_ap("A1"), _ap("A2"), _ap("A3"), _ap("A4")]
    writer.generate_copy.return_value = _copy()
    imager.generate.return_value = GeneratedImages(None, None)
    pub.publish.side_effect = [
        PublishResult("gid://x/1", "h1"),
        ShopifyError("boom on A2"),
        PublishResult("gid://x/3", "h3"),
    ]

    run_id = o.run(trigger=RunTrigger.MANUAL)
    run = db.get_run(run_id)
    # A1 and A3 succeed; A2 failed but run continued (not aborted)
    assert run.products_imported == 2
    assert run.status == RunStatus.PARTIAL


def test_run_marked_failed_if_scrape_list_fails(orch):
    o, db, apify, writer, imager, pub = orch
    apify.fetch_bestsellers_pool.side_effect = RuntimeError("apify down")
    run_id = o.run(trigger=RunTrigger.MANUAL)
    run = db.get_run(run_id)
    assert run.status == RunStatus.FAILED
    assert "apify down" in (run.error_message or "")


def test_run_partial_when_fewer_imports_than_target(orch):
    o, db, apify, writer, imager, pub = orch
    apify.fetch_bestsellers_pool.return_value = [
        BestsellerCandidate("A1", 1, "u"),
        BestsellerCandidate("A2", 2, "u"),
    ]   # only 2 from pool, target=3
    apify.fetch_product_detail.side_effect = [_ap("A1"), _ap("A2")]
    writer.generate_copy.return_value = _copy()
    imager.generate.return_value = GeneratedImages(None, None)
    pub.publish.side_effect = [
        PublishResult("gid://x/1", "h1"),
        PublishResult("gid://x/2", "h2"),
    ]
    run_id = o.run(trigger=RunTrigger.MANUAL)
    run = db.get_run(run_id)
    assert run.status == RunStatus.PARTIAL
    assert run.products_imported == 2


def test_filter_drops_blocked_brand(orch):
    o, db, apify, writer, imager, pub = orch
    # Override blocked_brands for this test
    o.blocked_brands = ["Apple"]
    apify.fetch_bestsellers_pool.return_value = [
        BestsellerCandidate("A1", 1, "u"),
        BestsellerCandidate("A2", 2, "u"),
        BestsellerCandidate("A3", 3, "u"),
    ]
    apple_p = ApifyProduct(
        asin="A1", title="iPhone", brand="Apple",
        categories=["Electronics"], price_amount=999.0,
        price_currency="GBP", features=[], description=None,
        images=[], variants=[], reviews_count=500,
    )
    apify.fetch_product_detail.side_effect = [apple_p, _ap("A2"), _ap("A3")]
    writer.generate_copy.return_value = _copy()
    imager.generate.return_value = GeneratedImages(None, None)
    pub.publish.side_effect = [
        PublishResult(f"gid://x/{i}", f"h{i}") for i in range(2)
    ]
    run_id = o.run(trigger=RunTrigger.MANUAL)
    run = db.get_run(run_id)
    # Only A2 and A3 should publish (A1 blocked)
    assert run.products_imported == 2
    assert run.status == RunStatus.PARTIAL  # target=3, got 2
