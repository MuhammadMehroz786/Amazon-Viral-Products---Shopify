from __future__ import annotations
import os
import secrets
from pathlib import Path
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from fastapi.templating import Jinja2Templates


# ---------------------------------------------------------------------------
# Editable credential fields. Value = is_secret (True → masked, never echoed).
# ---------------------------------------------------------------------------
_EDITABLE: dict[str, bool] = {
    "SHOPIFY_STORE_DOMAIN": False,
    "SHOPIFY_CLIENT_ID": False,
    "SHOPIFY_CLIENT_SECRET": True,
    "SHOPIFY_API_VERSION": False,
    "APIFY_TOKEN": True,
    "APIFY_MOVERS_ACTOR": False,
    "APIFY_PRODUCT_ACTOR": False,
    "OPENAI_API_KEY": True,
    "OPENAI_MODEL": False,
    "OPENAI_IMAGE_MODEL": False,
    "DASHBOARD_USER": False,
    "DASHBOARD_PASS": True,
}


def _category_for(key: str) -> str:
    if key.startswith("SHOPIFY_"):
        return "Shopify"
    if key.startswith("APIFY_"):
        return "Apify"
    if key.startswith("OPENAI_"):
        return "OpenAI"
    if key.startswith("DASHBOARD_"):
        return "Dashboard"
    return "Other"


def _write_env_changes(env_path: Path, changes: dict[str, str]) -> list[str]:
    """Apply only the keys present in `changes`. Returns the list of keys actually
    modified (so we can audit-log what changed). Atomic write via tmp+rename."""
    current = env_path.read_text().splitlines(keepends=False)
    seen: set[str] = set()
    modified: list[str] = []
    new_lines: list[str] = []
    for line in current:
        if "=" not in line or line.lstrip().startswith("#"):
            new_lines.append(line)
            continue
        key = line.split("=", 1)[0].strip()
        if key in changes and changes[key] is not None:
            new_value = changes[key]
            old_value = line.split("=", 1)[1]
            if new_value != old_value:
                new_lines.append(f"{key}={new_value}")
                modified.append(key)
                seen.add(key)
                continue
        new_lines.append(line)
        seen.add(key)
    # Append any changes for keys not already present in the file
    for key, val in changes.items():
        if key not in seen and val is not None:
            new_lines.append(f"{key}={val}")
            modified.append(key)
    tmp = env_path.with_suffix(env_path.suffix + ".tmp")
    tmp.write_text("\n".join(new_lines) + "\n")
    tmp.replace(env_path)  # atomic on POSIX
    return modified


def build_router(db, scheduler, settings):
    r = APIRouter()
    templates = Jinja2Templates(directory="templates")
    security = HTTPBasic()

    def _verify(creds: HTTPBasicCredentials = Depends(security)):
        ok_user = secrets.compare_digest(creds.username, settings.dashboard_user)
        ok_pass = secrets.compare_digest(creds.password, settings.dashboard_pass)
        if not (ok_user and ok_pass):
            raise HTTPException(401, "auth required",
                                headers={"WWW-Authenticate": "Basic"})

    @r.get("/", response_class=HTMLResponse)
    def index(request: Request, _=Depends(_verify)):
        return templates.TemplateResponse(request, "dashboard.html", {
            "schedule_cron": db.get_settings().schedule_cron,
            "runs": db.recent_runs(30),
            "active_run": db.active_run(),
            "next_run": scheduler.next_run_iso(),
        })

    @r.get("/partials/status", response_class=HTMLResponse)
    def status_partial(request: Request, _=Depends(_verify)):
        return templates.TemplateResponse(request, "partials/status_strip.html", {
            "active_run": db.active_run(),
            "next_run": scheduler.next_run_iso(),
        })

    @r.get("/partials/runs/{run_id}/row", response_class=HTMLResponse)
    def run_row(run_id: int, request: Request, _=Depends(_verify)):
        run = db.get_run(run_id)
        if not run:
            raise HTTPException(404)
        return templates.TemplateResponse(request, "partials/run_row.html", {"run": run})

    @r.get("/partials/runs/{run_id}/detail", response_class=HTMLResponse)
    def run_detail(run_id: int, request: Request, _=Depends(_verify)):
        run = db.get_run(run_id)
        if not run:
            raise HTTPException(404)
        return templates.TemplateResponse(request, "partials/run_detail.html", {
            "run": run,
            "events": db.get_events_for_run(run_id),
        })

    @r.get("/settings", response_class=HTMLResponse)
    def settings_page(request: Request, _=Depends(_verify), saved: int = 0):
        # Read current .env to show plain-field values (NOT secrets)
        env_path = Path(os.getenv("DOTENV_PATH", ".env"))
        current: dict[str, str] = {}
        if env_path.exists():
            for line in env_path.read_text().splitlines():
                if "=" in line and not line.lstrip().startswith("#"):
                    k, v = line.split("=", 1)
                    current[k.strip()] = v
        # For secrets, show whether they're set (•••• if non-empty), never the value
        fields = []
        for key, is_secret in _EDITABLE.items():
            val = current.get(key, "")
            fields.append({
                "key": key,
                "is_secret": is_secret,
                "shown_value": "" if is_secret else val,
                "placeholder": (
                    "•••• (leave empty to keep current)"
                    if is_secret and val
                    else "(not set)" if is_secret
                    else ""
                ),
                "category": _category_for(key),
            })
        return templates.TemplateResponse(request, "settings.html", {
            "fields": fields,
            "saved_count": saved,
        })

    @r.post("/settings", response_class=HTMLResponse)
    async def settings_save(request: Request, _=Depends(_verify)):
        form = await request.form()
        changes: dict[str, str] = {}
        for key, is_secret in _EDITABLE.items():
            val = form.get(key, "").strip()
            if is_secret:
                # Only update secrets if a new non-empty value was supplied
                if val:
                    changes[key] = val
            else:
                # Only update plain fields if a non-empty value was supplied
                if val:
                    changes[key] = val
        env_path = Path(os.getenv("DOTENV_PATH", ".env"))
        try:
            modified = _write_env_changes(env_path, changes)
            db.log_settings_change(
                changed_keys=modified,
                status="ok",
                message=f"updated keys: {', '.join(modified) if modified else '(none)'}",
            )
        except Exception as e:
            db.log_settings_change(
                changed_keys=[],
                status="error",
                message=str(e),
            )
            raise HTTPException(500, f"failed to save: {e}")
        # Redirect-after-POST so browser refresh does not resubmit
        return RedirectResponse(f"/settings?saved={len(modified)}", status_code=303)

    return r
