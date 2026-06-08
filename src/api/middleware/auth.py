"""JWT authentication middleware for FastAPI with permission scope support.

Supports two permission levels:
- "trading" — full access: can read status, execute orders, modify positions
- "readonly" — monitoring only: can read status but CANNOT execute trades

The scope is embedded in the JWT token at creation time and enforced
by the get_trading_user() dependency on write endpoints.
"""

import hashlib
import hmac
import uuid
from datetime import datetime, timedelta, timezone
from typing import Optional, Dict, Any, List

from fastapi import Request, HTTPException, status, Depends
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from jose import JWTError, jwt

from src.config import settings
from src.logger import get_logger

logger = get_logger("auth")

security = HTTPBearer()

# Valid permission scopes
SCOPE_TRADING = "trading"
SCOPE_READONLY = "readonly"
VALID_SCOPES = [SCOPE_TRADING, SCOPE_READONLY]

# MT5 login mode mapping for scope enforcement
# When logged in with readonly password, tokens must be readonly
MT5_SCOPE_MAP = {
    "trading": SCOPE_TRADING,
    "readonly": SCOPE_READONLY,
}


def create_access_token(
    data: Dict[str, Any],
    expires_delta: Optional[timedelta] = None,
    scope: str = SCOPE_TRADING,
) -> str:
    """Create a JWT access token with permission scope.

    Args:
        data: Payload data (must include "sub" for user identifier)
        expires_delta: Token expiry duration (default: 24h from settings)
        scope: Permission scope — "trading" or "readonly"

    Returns:
        Encoded JWT string
    """
    to_encode = data.copy()
    expire = datetime.now(timezone.utc) + (
        expires_delta or timedelta(hours=settings.jwt_access_token_expire_hours)
    )
    to_encode.update({
        "exp": expire,
        "iat": datetime.now(timezone.utc),
        "jti": str(uuid.uuid4()),
        "type": "access",
        "scope": scope,
    })
    return jwt.encode(to_encode, settings.jwt_secret, algorithm=settings.jwt_algorithm)


def create_refresh_token(data: Dict[str, Any]) -> str:
    """Create a JWT refresh token (always inherits scope from original auth)."""
    to_encode = data.copy()
    expire = datetime.now(timezone.utc) + timedelta(hours=settings.jwt_refresh_token_expire_hours)
    to_encode.update({
        "exp": expire,
        "iat": datetime.now(timezone.utc),
        "jti": str(uuid.uuid4()),
        "type": "refresh",
        # Refresh tokens carry the same scope as the original access token
        "scope": data.get("scope", SCOPE_TRADING),
    })
    return jwt.encode(to_encode, settings.jwt_secret, algorithm=settings.jwt_algorithm)


def decode_token(token: str) -> Dict[str, Any]:
    """Decode and validate a JWT token."""
    try:
        payload = jwt.decode(
            token, settings.jwt_secret, algorithms=[settings.jwt_algorithm]
        )
        return payload
    except JWTError as e:
        logger.warning(f"JWT decode error: {e}")
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired token",
            headers={"WWW-Authenticate": "Bearer"},
        )


async def get_current_user(
    credentials: HTTPAuthorizationCredentials = Depends(security),
) -> Dict[str, Any]:
    """Dependency to get current authenticated user from JWT.

    Returns the JWT payload with scope information.
    """
    token = credentials.credentials
    payload = decode_token(token)

    if payload.get("type") != "access":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid token type. Must be an access token.",
        )

    return payload


async def get_trading_user(
    credentials: HTTPAuthorizationCredentials = Depends(security),
) -> Dict[str, Any]:
    """Dependency for trade execution endpoints.

    Same as get_current_user, but also enforces that the token
    has 'trading' scope. Tokens created from a read-only MT5 login
    will have 'readonly' scope and will be rejected by this dependency.

    This enforces FR-022: trading password for execution, read-only for monitoring.
    """
    payload = await get_current_user(credentials)

    token_scope = payload.get("scope", SCOPE_READONLY)
    if token_scope != SCOPE_TRADING:
        logger.warning(
            f"Blocked trade execution attempt with read-only token "
            f"(user={payload.get('sub', 'unknown')})"
        )
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=(
                "This endpoint requires a trading-scoped token. "
                "The current token has read-only permissions. "
                "Please authenticate with trading credentials."
            ),
        )

    return payload


async def optional_auth(
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(security),
) -> Optional[Dict[str, Any]]:
    """Optional authentication — for WebSocket upgrade."""
    if credentials is None:
        return None
    try:
        return decode_token(credentials.credentials)
    except HTTPException:
        return None


def hash_password(token: str) -> str:
    """Hash a token (refresh token / password) using SHA-256.
    bcrypt has a 72-byte limit which JWTs exceed; SHA-256 handles arbitrary length."""
    return hashlib.sha256(token.encode()).hexdigest()


def verify_password(plain: str, hashed: str) -> bool:
    """Constant-time comparison of a token against its SHA-256 hash."""
    return hmac.compare_digest(hash_password(plain), hashed)
