from __future__ import annotations
from dataclasses import dataclass, field
import logging

from db import Database
from models import RunStatus, RunTrigger, EventStatus
from pipeline.apify_client import ApifyClient, ApifyError, ApifyProduct, BestsellerCandidate
from pipeline.openai_writer import OpenAIWriter
from pipeline.openai_imager import OpenAIImager, GeneratedImages
from pipeline.shopify_publisher import ShopifyPublisher, ShopifyError
from pipeline.scoring import filter_and_rank

log = logging.getLogger(__name__)


@dataclass
class Orchestrator:
    db: Database
    apify: ApifyClient
    writer: OpenAIWriter
    imager: OpenAIImager
    publisher: ShopifyPublisher
    products_per_run: int
    scrape_buffer: int           # per_source_limit for pool fetch
    source_urls: list[str]
    country_code: str = "GB"
    blocked_brands: list[str] = field(default_factory=list)
    blocked_category_keywords: list[str] = field(default_factory=list)
    min_reviews: int = 100

    def run(self, *, trigger: RunTrigger, run_id: int | None = None) -> int:
        # Callers may pre-create the run row (so they have the id without racing
        # the thread); otherwise we create it here.
        if run_id is None:
            run_id = self.db.create_run(trigger=trigger)
        log.info("Run %s started (trigger=%s)", run_id, trigger.value)

        # 1) Pool candidates from all source URLs
        try:
            pool = self.apify.fetch_bestsellers_pool(
                source_urls=self.source_urls,
                per_source_limit=self.scrape_buffer,
            )
            self.db.log_event(run_id, None, "scrape_list", EventStatus.OK,
                              f"pooled {len(pool)} unique asins from {len(self.source_urls)} sources")
        except Exception as e:
            self.db.log_event(run_id, None, "scrape_list", EventStatus.ERROR, str(e))
            self.db.finish_run(run_id, status=RunStatus.FAILED,
                               products_imported=0, error_message=str(e))
            return run_id

        # 2) Dedup against DB BEFORE expensive detail fetches
        fresh = [c for c in pool if not self.db.product_exists(c.asin)]
        skipped = len(pool) - len(fresh)
        if skipped:
            self.db.log_event(run_id, None, "dedup", EventStatus.SKIPPED,
                              f"{skipped} asins already imported")

        # 3) Sort by rank so we fetch details in priority order
        fresh.sort(key=lambda c: c.rank)

        # 4) Fetch detail for each, accumulate. Stop early once we have plenty
        #    of viable candidates (target_pool = products_per_run * 5).
        target_pool = self.products_per_run * 5
        candidates_with_details: list[tuple[BestsellerCandidate, ApifyProduct]] = []
        for cand in fresh:
            if len(candidates_with_details) >= target_pool:
                break
            try:
                prod = self.apify.fetch_product_detail(cand.asin, country_code=self.country_code)
                candidates_with_details.append((cand, prod))
                self.db.log_event(run_id, cand.asin, "scrape_detail", EventStatus.OK)
            except Exception as e:
                self.db.log_event(run_id, cand.asin, "scrape_detail", EventStatus.ERROR, str(e))
                continue

        # 5) Filter + score
        winners = filter_and_rank(
            candidates_with_details,
            blocked_brands=self.blocked_brands,
            blocked_category_keywords=self.blocked_category_keywords,
            min_reviews=self.min_reviews,
            top_n=self.products_per_run,
        )
        self.db.log_event(run_id, None, "filter", EventStatus.OK,
                          f"{len(candidates_with_details)} candidates -> {len(winners)} winners")

        # 6) Publish each winner
        imported = 0
        for w in winners:
            if self._publish_winner(run_id, w.candidate, w.product):
                imported += 1

        # 7) Finalize status
        if imported >= self.products_per_run:
            status = RunStatus.COMPLETED
        elif imported > 0:
            status = RunStatus.PARTIAL
        else:
            status = RunStatus.FAILED
        self.db.finish_run(run_id, status=status, products_imported=imported)
        log.info("Run %s finished status=%s imported=%s", run_id, status.value, imported)
        return run_id

    def _publish_winner(self, run_id: int, cand: BestsellerCandidate,
                        product: ApifyProduct) -> bool:
        """Generate copy -> generate images -> publish -> record. True on full success."""
        asin = cand.asin
        try:
            copy = self.writer.generate_copy(product)
            self.db.log_event(run_id, asin, "write_copy", EventStatus.OK)
        except Exception as e:
            self.db.log_event(run_id, asin, "write_copy", EventStatus.ERROR, str(e))
            return False
        try:
            images = self.imager.generate(product)
            ok = images.hero_path or images.lifestyle_path
            self.db.log_event(run_id, asin, "gen_images",
                              EventStatus.OK if ok else EventStatus.ERROR,
                              "hero+lifestyle" if ok else "both failed")
        except Exception as e:
            images = GeneratedImages(hero_path=None, lifestyle_path=None)
            self.db.log_event(run_id, asin, "gen_images", EventStatus.ERROR, str(e))
        try:
            result = self.publisher.publish(product=product, copy=copy, images=images)
            self.db.log_event(run_id, asin, "publish", EventStatus.OK,
                              result.shopify_product_gid)
            self.db.insert_product(
                asin=asin,
                shopify_product_gid=result.shopify_product_gid,
                shopify_handle=result.shopify_handle,
                title=copy.title,
                run_id=run_id,
            )
            return True
        except ShopifyError as e:
            self.db.log_event(run_id, asin, "publish", EventStatus.ERROR, str(e))
            return False
        except Exception as e:
            self.db.log_event(run_id, asin, "publish", EventStatus.ERROR, str(e))
            return False
