from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional
import uuid

import bcrypt
import jwt

from app.config.settings import get_settings
from app.core.exceptions import UnauthorizedError


settings = get_settings()


def hash_password(password: str) -> str:
    password_bytes = password.encode("utf-8")
    salt = bcrypt.gensalt(rounds=12)
    return bcrypt.hashpw(password_bytes, salt).decode("utf-8")


def verify_password(
    plain_password: str,
    hashed_password: Optional[str],
) -> bool:
    if not hashed_password:
        return False

    try:
        return bcrypt.checkpw(
            plain_password.encode("utf-8"),
            hashed_password.encode("utf-8"),
        )
    except Exception:
        return False


def create_access_token(
    subject,
    email,
    role,
    expires_delta=None,
    token_version=0,
) -> str:
    now = datetime.now(timezone.utc)
    expire = now + (
        expires_delta
        or timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES)
    )

    payload = {
        "sub": str(subject),
        "email": email,
        "role": role,
        "token_version": token_version,
        "type": "access",
        "exp": expire,
        "iat": now,
    }

    return jwt.encode(
        payload,
        settings.SECRET_KEY,
        algorithm=settings.ALGORITHM,
    )


def create_refresh_token(
    subject,
    expires_delta=None,
) -> str:
    now = datetime.now(timezone.utc)
    expire = now + (
        expires_delta
        or timedelta(days=settings.REFRESH_TOKEN_EXPIRE_DAYS)
    )

    payload = {
        "sub": str(subject),
        "type": "refresh",
        "jti": str(uuid.uuid4()),
        "exp": expire,
        "iat": now,
    }

    return jwt.encode(
        payload,
        settings.SECRET_KEY,
        algorithm=settings.ALGORITHM,
    )


def decode_token(token: str) -> Dict[str, Any]:
    try:
        payload = jwt.decode(
            token,
            settings.SECRET_KEY,
            algorithms=[settings.ALGORITHM],
        )
        return payload

    except jwt.ExpiredSignatureError:
        raise UnauthorizedError(
            message="Token has expired. Please log in again.",
            detail={"reason": "token_expired"},
        )

    except jwt.InvalidTokenError as exc:
        raise UnauthorizedError(
            message="Invalid authentication credentials.",
            detail={"reason": str(exc)},
        )
