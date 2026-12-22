from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta, timezone
from typing import Any

import asyncpg
import bcrypt
import jwt
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field, field_validator

from app.config import Settings
from app.db import get_pool

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/auth", tags=["auth"])

JWT_ALGORITHM = "HS256"
JWT_EXPIRE_HOURS = 24
BCRYPT_ROUNDS = 10


class SignupRequest(BaseModel):
    # Extra fields (including any client-sent "role") are silently ignored.
    email: str = Field(min_length=5, max_length=254)
    password: str = Field(min_length=4, max_length=72)
    name: str = Field(min_length=1, max_length=80)

    @field_validator("email")
    @classmethod
    def normalize_email(cls, value: str) -> str:
        cleaned = value.strip().lower()
        local, sep, domain = cleaned.partition("@")
        if not sep or not local or "." not in domain or " " in cleaned:
            raise ValueError("Invalid email address")
        return cleaned

    @field_validator("name")
    @classmethod
    def strip_name(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Name cannot be empty")
        return cleaned

    @field_validator("password")
    @classmethod
    def check_password_bytes(cls, value: str) -> str:
        if len(value.encode("utf-8")) > 72:
            raise ValueError("Password must be at most 72 UTF-8 bytes")
        return value


class LoginRequest(BaseModel):
    email: str = Field(min_length=1, max_length=254)
    password: str = Field(min_length=1, max_length=72)

    @field_validator("email")
    @classmethod
    def normalize_email(cls, value: str) -> str:
        return value.strip().lower()


def hash_password_sync(password: str) -> str:
    salt = bcrypt.gensalt(rounds=BCRYPT_ROUNDS)
    return bcrypt.hashpw(password.encode("utf-8"), salt).decode("utf-8")


def verify_password_sync(password: str, password_hash: str) -> bool:
    try:
        return bcrypt.checkpw(password.encode("utf-8"), password_hash.encode("utf-8"))
    except ValueError:
        return False


def create_access_token(user: dict[str, Any], jwt_secret: str) -> str:
    if not jwt_secret:
        raise RuntimeError("JWT_SECRET is not configured")
    now = datetime.now(timezone.utc)
    payload = {
        "sub": str(user["id"]),
        "email": user["email"],
        "name": user["name"],
        "role": user["role"],
        "iat": now,
        "exp": now + timedelta(hours=JWT_EXPIRE_HOURS),
    }
    return jwt.encode(payload, jwt_secret, algorithm=JWT_ALGORITHM)


def decode_access_token(token: str, jwt_secret: str) -> dict[str, Any]:
    if not jwt_secret:
        raise HTTPException(status_code=503, detail="Auth is not configured")
    try:
        return jwt.decode(token, jwt_secret, algorithms=[JWT_ALGORITHM])
    except jwt.PyJWTError as exc:
        raise HTTPException(status_code=401, detail="Invalid or expired token") from exc


def _require_pool() -> asyncpg.Pool:
    pool = get_pool()
    if pool is None:
        raise HTTPException(status_code=503, detail="Database is unavailable")
    return pool


def _get_settings(request: Request) -> Settings:
    return request.app.state.settings


def _extract_bearer_token(request: Request) -> str:
    header = request.headers.get("Authorization", "")
    scheme, sep, token = header.partition(" ")
    if not sep or scheme.lower() != "bearer" or not token.strip():
        raise HTTPException(status_code=401, detail="Authentication required")
    return token.strip()


def _serialize_user(row: asyncpg.Record) -> dict[str, Any]:
    return {
        "id": int(row["id"]),
        "email": row["email"],
        "name": row["name"],
        "role": row["role"],
    }


async def get_current_user(request: Request) -> dict[str, Any]:
    settings = _get_settings(request)
    token = _extract_bearer_token(request)
    claims = decode_access_token(token, settings.jwt_secret)

    try:
        user_id = int(claims["sub"])
    except (KeyError, ValueError, TypeError) as exc:
        raise HTTPException(status_code=401, detail="Invalid token subject") from exc

    pool = _require_pool()
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            "SELECT id, email, name, role FROM users WHERE id = $1",
            user_id,
        )
    if row is None:
        raise HTTPException(status_code=401, detail="User not found")
    return _serialize_user(row)


async def require_admin(user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    if user["role"] != "admin":
        raise HTTPException(status_code=403, detail="Admin access required")
    return user


async def seed_admin(pool: asyncpg.Pool | None, settings: Settings) -> None:
    if pool is None:
        return
    if not settings.admin_email or not settings.admin_password:
        logger.warning("ADMIN_EMAIL/ADMIN_PASSWORD not set; skipping admin seed.")
        return

    pw_hash = await asyncio.to_thread(hash_password_sync, settings.admin_password)
    async with pool.acquire() as conn:
        await conn.execute(
            """
            INSERT INTO users (email, name, password_hash, role)
            VALUES ($1, $2, $3, 'admin')
            ON CONFLICT (email) DO NOTHING
            """,
            settings.admin_email,
            "Match Admin",
            pw_hash,
        )
    logger.info("Admin account checked/seeded for %s.", settings.admin_email)


@router.post("/signup")
async def signup(payload: SignupRequest, request: Request):
    settings = _get_settings(request)
    if not settings.jwt_secret:
        raise HTTPException(status_code=503, detail="Auth is not configured")
    pool = _require_pool()

    # Run bcrypt in a worker thread so CPU hashing never delays WebSocket fan-out.
    pw_hash = await asyncio.to_thread(hash_password_sync, payload.password)

    try:
        async with pool.acquire() as conn:
            row = await conn.fetchrow(
                """
                INSERT INTO users (email, name, password_hash, role)
                VALUES ($1, $2, $3, 'fan')
                RETURNING id, email, name, role
                """,
                payload.email,
                payload.name,
                pw_hash,
            )
    except asyncpg.UniqueViolationError as exc:
        raise HTTPException(status_code=409, detail="Email already registered") from exc

    user = _serialize_user(row)
    token = create_access_token(user, settings.jwt_secret)
    return {"token": token, "user": user}


@router.post("/login")
async def login(payload: LoginRequest, request: Request):
    settings = _get_settings(request)
    if not settings.jwt_secret:
        raise HTTPException(status_code=503, detail="Auth is not configured")
    pool = _require_pool()

    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            "SELECT id, email, name, password_hash, role FROM users WHERE email = $1",
            payload.email,
        )
    if row is None:
        raise HTTPException(status_code=401, detail="Invalid email or password")

    valid = await asyncio.to_thread(
        verify_password_sync,
        payload.password,
        row["password_hash"],
    )
    if not valid:
        raise HTTPException(status_code=401, detail="Invalid email or password")

    user = _serialize_user(row)
    token = create_access_token(user, settings.jwt_secret)
    return {"token": token, "user": user}
