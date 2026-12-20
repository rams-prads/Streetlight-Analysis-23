import hashlib
import hmac
import os
import datetime
import logging
import secrets
from pathlib import Path
from typing import Dict, Any, Optional
from jose import jwt
from app.core.config import settings

logger = logging.getLogger(__name__)

ALGORITHM = "HS256"
ACCESS_TOKEN_EXPIRE_MINUTES = settings.ACCESS_TOKEN_EXPIRE_MINUTES
# Where development keeps its own random signing key (git ignores it). Outside development JWT_SECRET_KEY must be set.
_DEV_SECRET_FILE = Path(os.getenv("JWT_DEV_SECRET_FILE", str(Path(__file__).resolve().parents[2] / ".dev-jwt-secret")))
MIN_PASSWORD_LENGTH = 8


def _load_secret() -> str:
    if settings.JWT_SECRET_KEY:
        if len(settings.JWT_SECRET_KEY) < 32:
            logger.warning("JWT_SECRET_KEY is shorter than 32 characters; use a long random value.")
        return settings.JWT_SECRET_KEY
    if not settings.is_development:
        raise RuntimeError("JWT_SECRET_KEY must be set when ENVIRONMENT is not 'development'.")
    try:
        if _DEV_SECRET_FILE.exists():
            kept = _DEV_SECRET_FILE.read_text().strip()
            if kept:
                return kept
        made = secrets.token_urlsafe(48)
        _DEV_SECRET_FILE.write_text(made)
        try:
            _DEV_SECRET_FILE.chmod(0o600)
        except OSError:
            pass
        return made
    except OSError:
        # read-only folder: a key for this run only (signing in again after a restart is the only cost)
        return secrets.token_urlsafe(48)


SECRET_KEY = _load_secret()


def derived_secret(purpose: str) -> str:
    """A key for one purpose (for example signing printed documents), made from the token key, so no key lives in the code."""
    return hmac.new(SECRET_KEY.encode("utf-8"), purpose.encode("utf-8"), hashlib.sha256).hexdigest()


def hash_password(password: str) -> str:
    salt = os.urandom(16)
    key = hashlib.pbkdf2_hmac('sha256', password.encode('utf-8'), salt, 100000)
    return f"{salt.hex()}:{key.hex()}"


def unusable_password_hash() -> str:
    """A hash no password matches: for accounts that must have a password set by an administrator before first sign-in."""
    return hash_password(secrets.token_urlsafe(32))


def verify_password(plain_password: str, hashed_password: str) -> bool:
    try:
        parts = hashed_password.split(':')
        if len(parts) != 2:
            return False
        salt = bytes.fromhex(parts[0])
        key = bytes.fromhex(parts[1])
        new_key = hashlib.pbkdf2_hmac('sha256', plain_password.encode('utf-8'), salt, 100000)
        return hmac.compare_digest(key, new_key)
    except Exception:
        return False


def create_access_token(data: Dict[str, Any], expires_delta: Optional[datetime.timedelta] = None) -> str:
    to_encode = data.copy()
    now = datetime.datetime.now(datetime.timezone.utc)
    expire = now + (expires_delta or datetime.timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES))
    to_encode.update({"exp": expire, "iat": now, "iss": "purojas-core"})
    return jwt.encode(to_encode, SECRET_KEY, algorithm=ALGORITHM)


def decode_access_token(token: str) -> Optional[Dict[str, Any]]:
    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
        return payload
    except Exception:
        return None
