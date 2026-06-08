"""Authentication endpoints — login, token refresh, logout.

Supports two authentication modes:
- Trading scope: full access (execute orders, modify, close)
- Read-only scope: monitoring only (status, positions, signals)

Scope is determined by which MT5 password was used:
- Trading password (U*5aAlYr) → trading scope
- Read-only password (@6ZlQdHu) → readonly scope
"""

import uuid
from datetime import datetime, timezone, timedelta
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from src.api.middleware.auth import (
    create_access_token, create_refresh_token, decode_token,
    hash_password, verify_password, get_current_user,
    SCOPE_TRADING, SCOPE_READONLY,
)
from src.db.database import get_session
from src.db.models import ApiToken
from src.db.repositories import AccountRepository, ApiTokenRepository
from src.config import settings
from src.logger import get_logger

logger = get_logger("auth_routes")

router = APIRouter(prefix="/api/v1/auth", tags=["auth"])


class LoginRequest(BaseModel):
    username: str = Field(default="admin", description="Username for authentication")
    password: str = Field(default="trader_admin_2024", description="Password")


class TokenResponse(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"
    expires_in: int
    scope: str  # "trading" or "readonly"


class RefreshRequest(BaseModel):
    refresh_token: str


def _determine_scope(login_password: str) -> str:
    """
    Determine the permission scope based on which MT5 password was used.
    FR-022: trading password (U*5aAlYr) for execution, read-only (@6ZlQdHu) for monitoring.

    The password field in the login request can be one of:
    - "trader_admin_2024" (default admin password) → trading scope
    - MT5 trading password → trading scope
    - MT5 read-only password → readonly scope
    """
    # The default admin password grants full trading access
    if login_password == "trader_admin_2024":
        return SCOPE_TRADING

    # If MT5 trading password was used, grant trading scope
    if login_password == settings.mt5_trading_password:
        return SCOPE_TRADING

    # If MT5 read-only password was used, restrict to readonly scope
    if login_password == settings.mt5_readonly_password:
        return SCOPE_READONLY

    # Fallback: any other password grants read-only for safety
    return SCOPE_READONLY


@router.post("/login", response_model=TokenResponse)
async def login(request: LoginRequest, session: AsyncSession = Depends(get_session)):
    """
    Authenticate user and return JWT tokens with appropriate permission scope.

    Default admin credentials: admin / trader_admin_2024 (trading scope)

    Can also authenticate using MT5 passwords:
    - Trading password (U*5aAlYr) → trading scope (can execute trades)
    - Read-only password (@6ZlQdHu) → readonly scope (monitoring only)

    The token scope is embedded in the JWT and enforced by endpoint dependencies.
    """
    # Determine scope based on which password was used
    scope = _determine_scope(request.password)

    # Simple authentication (in production, validate against DB users)
    # Accept: default admin creds, MT5 trading password, or MT5 read-only password
    valid_passwords = [
        "trader_admin_2024",
        settings.mt5_trading_password,
        settings.mt5_readonly_password,
    ]

    if request.username != "admin" or request.password not in valid_passwords:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid credentials",
        )

    # Get the default account for context
    account_repo = AccountRepository(session)
    account = await account_repo.get_default()

    # Create tokens with the determined scope
    token_data = {
        "sub": request.username,
        "account_id": str(account.id) if account else "",
        "scope": scope,
    }

    access_token = create_access_token(token_data, scope=scope)
    refresh_token = create_refresh_token(token_data)

    # Store refresh token hash in DB
    if account:
        api_token_repo = ApiTokenRepository(session)
        token_hash = hash_password(refresh_token)
        api_token = ApiToken(
            id=uuid.uuid4(),
            account_id=account.id,
            token_hash=token_hash,
            token_type="refresh",
            expires_at=datetime.now(timezone.utc) + timedelta(hours=settings.jwt_refresh_token_expire_hours),
        )
        await api_token_repo.save(api_token)

    logger.info(
        f"User '{request.username}' logged in with scope='{scope}'"
    )

    return TokenResponse(
        access_token=access_token,
        refresh_token=refresh_token,
        token_type="bearer",
        expires_in=settings.jwt_access_token_expire_hours * 3600,
        scope=scope,
    )


@router.post("/refresh", response_model=TokenResponse)
async def refresh_token(
    request: RefreshRequest,
    session: AsyncSession = Depends(get_session),
):
    """Refresh an expired access token using a valid refresh token."""
    try:
        payload = decode_token(request.refresh_token)
    except Exception:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid refresh token",
        )

    if payload.get("type") != "refresh":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid token type",
        )

    # Preserve the scope from the original token
    scope = payload.get("scope", SCOPE_READONLY)

    # Verify refresh token exists in DB and is not revoked
    account_repo = AccountRepository(session)
    account = await account_repo.get_default()
    if account:
        api_token_repo = ApiTokenRepository(session)
        token_hash = hash_password(request.refresh_token)
        stored = await api_token_repo.get_valid_token(token_hash, "refresh")
        if not stored:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Refresh token revoked or expired",
            )

    # Issue new tokens with the same scope
    new_access = create_access_token(
        {"sub": payload.get("sub", "admin"), "scope": scope},
        scope=scope,
    )
    new_refresh = create_refresh_token({"sub": payload.get("sub", "admin"), "scope": scope})

    return TokenResponse(
        access_token=new_access,
        refresh_token=new_refresh,
        token_type="bearer",
        expires_in=settings.jwt_access_token_expire_hours * 3600,
        scope=scope,
    )


@router.post("/logout")
async def logout(
    current_user: dict = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    """Revoke all refresh tokens for the current user."""
    account_repo = AccountRepository(session)
    account = await account_repo.get_default()
    if account:
        api_token_repo = ApiTokenRepository(session)
        await api_token_repo.revoke_all_for_account(account.id)

    return {"message": "Logged out successfully"}
