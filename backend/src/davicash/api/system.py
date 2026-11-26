"""Stato dei servizi, risorse e backup."""

from __future__ import annotations

import os
import shutil
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import psutil  # type: ignore[import-untyped]
from fastapi import APIRouter, Depends
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from davicash import __version__
from davicash.api.security import auth_active, require_auth
from davicash.core import appconfig
from davicash.core.config import get_settings
from davicash.core.db import get_session
from davicash.models import AccessLog, Notification, Signal, SystemHeartbeat

router = APIRouter(prefix="/system", dependencies=[Depends(require_auth)])
_started = time.time()


def resources() -> dict[str, Any]:
    vm = psutil.virtual_memory()
    du = shutil.disk_usage("/")
    return {
        "cpu_percent": psutil.cpu_percent(interval=None),
        "load_avg": list(os.getloadavg()),
        "mem_percent": vm.percent,
        "mem_available_mb": round(vm.available / 1e6),
        "disk_percent": round(100 * du.used / du.total, 1),
        "disk_free_gb": round(du.free / 1e9, 1),
    }


def backup_info(path: str) -> dict[str, Any]:
    p = Path(path)
    files = sorted(p.glob("*.sql.gz"), key=lambda f: f.stat().st_mtime) if p.is_dir() else []
    if not files:
        return {"available": False, "dir": path}
    last = files[-1]
    st = last.stat()
    return {
        "available": True,
        "dir": path,
        "count": len(files),
        "latest": last.name,
        "size_mb": round(st.st_size / 1e6, 2),
        "age_hours": round((time.time() - st.st_mtime) / 3600, 1),
    }


@router.get("/status")
async def status(session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    s = get_settings()
    now = datetime.now(UTC)
    db_ok = True
    try:
        await session.execute(text("SELECT 1"))
    except Exception:  # noqa: BLE001
        db_ok = False
    hbs: dict[str, dict[str, Any]] = {
        h.component: {
            "status": h.status,
            "age_s": (now - h.updated_at).total_seconds(),
            "detail": h.detail,
        }
        for h in (await session.execute(select(SystemHeartbeat))).scalars()
    }
    eng = hbs.get("engine")
    services = {
        "database": "ok" if db_ok else "down",
        "engine": "ok"
        if eng and float(eng["age_s"]) < 3 * s.heartbeat_interval_s
        else ("stale" if eng else "no_heartbeat"),
        "feed": (hbs.get("feed") or {}).get("status", "no_data"),
    }
    pend = (
        await session.execute(
            select(func.count()).select_from(Notification).where(Notification.status == "pending")
        )
    ).scalar_one()
    failed = (
        await session.execute(
            select(func.count()).select_from(Notification).where(Notification.status == "failed")
        )
    ).scalar_one()
    nsig = (await session.execute(select(func.count()).select_from(Signal))).scalar_one()
    logins = (
        (await session.execute(select(AccessLog).order_by(AccessLog.id.desc()).limit(8)))
        .scalars()
        .all()
    )
    healthy = db_ok and services["engine"] == "ok"
    return {
        "version": __version__,
        "healthy": healthy,
        "uptime_s": round(time.time() - _started),
        "services": services,
        "mode": await appconfig.get_mode(session, s.operation_mode),
        "live_trading": "DISABILITATO (non implementato)",
        "provider": s.data_provider,
        "symbol": s.symbol,
        "resources": resources(),
        "backup": backup_info(s.backup_dir),
        "telegram": {
            "configured": bool(s.telegram_bot_token and s.telegram_chat_id),
            "pending": pend,
            "failed": failed,
        },
        "auth": {
            "required": auth_active(),
            "jwt_configured": len(s.jwt_secret) >= 32,
            "password_configured": bool(s.admin_password_hash),
        },
        "signals_total": nsig,
        "heartbeats": {
            k: {"status": v["status"], "age_s": round(float(v["age_s"]), 1)} for k, v in hbs.items()
        },
        "recent_access": [{"ts": a.ts.isoformat(), "ip": a.ip, "event": a.event} for a in logins],
    }
