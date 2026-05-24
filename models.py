from __future__ import annotations
from dataclasses import dataclass
from datetime import datetime
from enum import Enum
from typing import Optional


class RunStatus(str, Enum):
    RUNNING = "running"
    COMPLETED = "completed"
    PARTIAL = "partial"
    FAILED = "failed"


class RunTrigger(str, Enum):
    SCHEDULED = "scheduled"
    MANUAL = "manual"


class EventStatus(str, Enum):
    OK = "ok"
    SKIPPED = "skipped"
    ERROR = "error"


@dataclass
class Run:
    id: int
    started_at: datetime
    finished_at: Optional[datetime]
    status: RunStatus
    trigger: RunTrigger
    products_imported: int
    error_message: Optional[str]


@dataclass
class Product:
    asin: str
    shopify_product_gid: str
    shopify_handle: Optional[str]
    title: Optional[str]
    run_id: int
    created_at: datetime


@dataclass
class RunEvent:
    id: int
    run_id: int
    asin: Optional[str]
    step: str
    status: EventStatus
    message: Optional[str]
    created_at: datetime


@dataclass
class ScheduleSettings:
    schedule_cron: str
    updated_at: datetime
