"""Autenticazione della dashboard: password (argon2) -> JWT a scadenza breve; registro degli accessi; rate limit sul login."""

from __future__ import annotations

import time
from collections import defaultdict, deque
from datetime import UTC, datetime, timedelta
from typing import Any

import jwt
import structlog
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from fastapi import APIRouter, Header, HTTPException, Query, Request
from pydantic import BaseModel

from davicash.core.config import get_settings
from davicash.core.db import get_sessionmaker
from davicash.models import AccessLog

log = structlog.get_logger()
router = APIRouter(prefix="/auth", tags=["auth"])
_ph = PasswordHasher()
_fails: dict[str, deque[float]] = defaultdict(deque)
MAX_FAILS, WINDOW_S = 5, 300


class Login(BaseModel):
    password: str


def ip_of(request: Request) -> str:
    xff = request.headers.get("x-forwarded-for")
    return (xff.split(",")[0].strip() if xff else (request.client.host if request.client else "?"))[
        :64
    ]


async def log_access(ip: str, event: str, path: str = "", ua: str = "") -> None:
    try:
        async with get_sessionmaker()() as s:
            s.add(AccessLog(ip=ip, event=event, path=path[:120], user_agent=ua[:200]))
            await s.commit()
    except Exception:  # noqa: BLE001 - il log non deve mai rompere la richiesta
        log.warning("access_log_failed")


def make_token(ttl_hours: int | None = None) -> tuple[str, datetime]:
    s = get_settings()
    exp = datetime.now(UTC) + timedelta(hours=ttl_hours or s.jwt_ttl_hours)
    return jwt.encode(
        {"sub": "admin", "exp": exp, "iat": datetime.now(UTC)}, s.jwt_secret, algorithm="HS256"
    ), exp


def verify_token(token: str | None) -> bool:
    s = get_settings()
    if not token:
        return False
    if s.dashboard_token and token == s.dashboard_token:
        return True
    if not s.jwt_secret:
        return False
    try:
        jwt.decode(token, s.jwt_secret, algorithms=["HS256"], options={"require": ["exp"]})
        return True
    except jwt.PyJWTError:
        return False


def auth_active() -> bool:
    s = get_settings()
    return bool(s.auth_required or s.dashboard_token)


async def require_auth(
    request: Request,
    authorization: str | None = Header(default=None),
    x_dashboard_token: str | None = Header(default=None),
    token: str | None = Query(default=None),
) -> None:
    if not auth_active():
        return
    s = get_settings()
    if (
        s.auth_required
        and (not s.admin_password_hash or len(s.jwt_secret) < 32)
        and not s.dashboard_token
    ):
        raise HTTPException(
            503, "autenticazione non configurata (ADMIN_PASSWORD_HASH / JWT_SECRET >= 32 caratteri)"
        )
    bearer = (
        authorization[7:] if authorization and authorization.lower().startswith("bearer ") else None
    )
    if not (verify_token(bearer) or verify_token(x_dashboard_token) or verify_token(token)):
        await log_access(
            ip_of(request), "api_denied", request.url.path, request.headers.get("user-agent", "")
        )
        raise HTTPException(401, "autenticazione richiesta")


@router.post("/login")
async def login(body: Login, request: Request) -> dict[str, Any]:
    s = get_settings()
    ip = ip_of(request)
    now = time.monotonic()
    q = _fails[ip]
    while q and now - q[0] > WINDOW_S:
        q.popleft()
    if len(q) >= MAX_FAILS:
        await log_access(ip, "login_blocked", "/auth/login", request.headers.get("user-agent", ""))
        raise HTTPException(429, "troppi tentativi: riprova tra qualche minuto")
    if not s.admin_password_hash or len(s.jwt_secret) < 32:
        raise HTTPException(503, "autenticazione non configurata")
    ok: bool
    try:
        ok = bool(_ph.verify(s.admin_password_hash, body.password))
    except (VerificationError, InvalidHashError):
        ok = False
    if not ok:
        q.append(now)
        await log_access(ip, "login_fail", "/auth/login", request.headers.get("user-agent", ""))
        raise HTTPException(401, "password errata")
    q.clear()
    token, exp = make_token()
    await log_access(ip, "login_ok", "/auth/login", request.headers.get("user-agent", ""))
    return {"token": token, "expires_at": exp.isoformat()}


@router.get("/me")
async def me(
    request: Request,
    authorization: str | None = Header(default=None),
    token: str | None = Query(default=None),
) -> dict[str, Any]:
    bearer = (
        authorization[7:] if authorization and authorization.lower().startswith("bearer ") else None
    )
    return {
        "authenticated": verify_token(bearer) or verify_token(token),
        "auth_required": auth_active(),
    }
