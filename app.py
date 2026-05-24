from __future__ import annotations
import os
import threading
from pathlib import Path
from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from config import Settings
from db import Database
from models import RunTrigger
from scheduler import RunScheduler
from pipeline.apify_client import ApifyClient
from pipeline.openai_writer import OpenAIWriter
from pipeline.openai_imager import OpenAIImager
from pipeline.shopify_publisher import ShopifyPublisher
from pipeline.orchestrator import Orchestrator
from routes.api import build_router as build_api
from routes.dashboard import build_router as build_dashboard


def _build_settings() -> Settings:
    return Settings()  # reads .env


def _build_pipeline(settings: Settings, db: Database, image_dir: Path) -> Orchestrator:
    return Orchestrator(
        db=db,
        apify=ApifyClient(
            token=settings.apify_token,
            movers_actor=settings.apify_movers_actor,
            product_actor=settings.apify_product_actor,
        ),
        writer=OpenAIWriter(api_key=settings.openai_api_key,
                            model=settings.openai_model),
        imager=OpenAIImager(api_key=settings.openai_api_key,
                            model=settings.openai_image_model,
                            output_dir=image_dir),
        publisher=ShopifyPublisher(
            store_domain=settings.shopify_store_domain,
            client_id=settings.shopify_client_id,
            client_secret=settings.shopify_client_secret,
            api_version=settings.shopify_api_version,
            default_inventory=settings.default_inventory,
            markup_multiplier=settings.markup_multiplier(),
        ),
        products_per_run=settings.products_per_run,
        scrape_buffer=settings.scrape_buffer,
        source_urls=settings.amazon_source_urls,
        country_code=settings.amazon_country_code,
        blocked_brands=settings.blocked_brands,
        blocked_category_keywords=settings.blocked_category_keywords,
        min_reviews=settings.min_reviews,
    )


# ---- singletons ----
settings = _build_settings()
DB_PATH = Path(os.getenv("DB_PATH", "data/data.db"))
IMG_DIR = Path(os.getenv("STATIC_IMAGE_DIR", "static/images"))
IMG_DIR.mkdir(parents=True, exist_ok=True)

db = Database(DB_PATH)
db.init_schema()

orchestrator = _build_pipeline(settings, db, IMG_DIR)


def _run_in_background(*, trigger: RunTrigger) -> int:
    """Start a run on a worker thread, return the run_id as soon as the
    orchestrator has created the row."""
    import time
    threading.Thread(
        target=lambda: orchestrator.run(trigger=trigger),
        daemon=True,
    ).start()
    # Wait briefly for the orchestrator to create its run row, then return its id.
    for _ in range(100):  # up to ~1s
        ar = db.active_run()
        if ar:
            return ar.id
        time.sleep(0.01)
    raise RuntimeError("orchestrator failed to start a run within 1s")


def _scheduled_run() -> None:
    """Skip the scheduled run if a manual run is still in progress."""
    if db.active_run() is not None:
        return
    orchestrator.run(trigger=RunTrigger.SCHEDULED)


scheduler = RunScheduler(db=db, run_callback=_scheduled_run)


from contextlib import asynccontextmanager


@asynccontextmanager
async def _lifespan(app: FastAPI):
    scheduler.start()
    try:
        yield
    finally:
        scheduler.shutdown()


app = FastAPI(title="Amazon -> Shopify Automation", lifespan=_lifespan)
app.include_router(build_api(db, orchestrator, scheduler, settings, _run_in_background))
app.include_router(build_dashboard(db, scheduler, settings))
# Mount /static at the parent of IMG_DIR so generated images at IMG_DIR/{asin}_hero.png
# are reachable at /static/images/{asin}_hero.png.
STATIC_ROOT = IMG_DIR.parent
STATIC_ROOT.mkdir(parents=True, exist_ok=True)
app.mount("/static", StaticFiles(directory=str(STATIC_ROOT)), name="static")
