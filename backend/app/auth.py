"""Who is asking. Every account call, and optionally the game socket, carries
an access token; this turns it into a user id or refuses it.

Two kinds of token are understood:

* Supabase session tokens (production). New projects sign them with a
  private key and publish the public half at a well-known address; older
  projects share one secret. Both are handled.
* Tokens this server issues itself (development and tests), so the whole
  system runs with no Supabase project.
"""
from __future__ import annotations

import time
import uuid
from dataclasses import dataclass
from typing import Any, Optional

import jwt

from .config import Config

DEV_TOKEN_DAYS = 30
SUPABASE_AUDIENCE = "authenticated"


class AuthError(Exception):
    """The token is missing, malformed, expired or not ours."""


@dataclass(frozen=True)
class User:
    id: str
    name: str = ""
    email: Optional[str] = None


class Auth:
    def __init__(self, cfg: Config, jwks: Optional[Any] = None) -> None:
        self.cfg = cfg
        # Fetches and caches Supabase's public keys. Injected in tests.
        self._jwks = jwks
        if self._jwks is None and cfg.auth_mode == "supabase" and cfg.supabase_url:
            self._jwks = jwt.PyJWKClient(f"{cfg.supabase_url}/auth/v1/.well-known/jwks.json", cache_keys=True, lifespan=3600)

    # ---- development tokens ------------------------------------------------
    def issue_dev(self, name: str, user_id: Optional[str] = None) -> tuple[str, User]:
        if self.cfg.auth_mode != "dev":
            raise AuthError("This server does not issue its own tokens")
        user = User(id=user_id or str(uuid.uuid4()), name=name.strip()[:40])
        now = int(time.time())
        token = jwt.encode({"sub": user.id, "name": user.name, "iat": now, "exp": now + DEV_TOKEN_DAYS * 86400, "iss": "fortirl-dev"},
                           self.cfg.dev_auth_secret, algorithm="HS256")
        return token, user

    # ---- checking ----------------------------------------------------------
    def verify(self, token: Optional[str]) -> User:
        if not token:
            raise AuthError("Sign in first")
        try:
            claims = self._claims(token)
        except jwt.ExpiredSignatureError:
            raise AuthError("Your session has expired. Sign in again.") from None
        except jwt.PyJWTError as e:
            raise AuthError("That session is not valid") from e
        sub = claims.get("sub")
        if not isinstance(sub, str) or not sub:
            raise AuthError("That session is not valid")
        meta = claims.get("user_metadata") if isinstance(claims.get("user_metadata"), dict) else {}
        name = claims.get("name") or meta.get("name") or meta.get("full_name") or ""
        return User(id=sub, name=str(name)[:40], email=claims.get("email"))

    def _claims(self, token: str) -> dict[str, Any]:
        if self.cfg.auth_mode == "dev":
            return jwt.decode(token, self.cfg.dev_auth_secret, algorithms=["HS256"], issuer="fortirl-dev")
        alg = jwt.get_unverified_header(token).get("alg", "")
        if alg == "HS256":
            if not self.cfg.supabase_jwt_secret:
                raise jwt.InvalidTokenError("no shared secret configured")
            return jwt.decode(token, self.cfg.supabase_jwt_secret, algorithms=["HS256"], audience=SUPABASE_AUDIENCE)
        if alg in ("ES256", "RS256") and self._jwks is not None:
            key = self._jwks.get_signing_key_from_jwt(token)
            return jwt.decode(token, key.key, algorithms=[alg], audience=SUPABASE_AUDIENCE)
        raise jwt.InvalidTokenError(f"unsupported algorithm {alg!r}")


def bearer(header: Optional[str]) -> Optional[str]:
    """The token out of an `Authorization: Bearer ...` header."""
    if not header:
        return None
    kind, _, value = header.partition(" ")
    return value.strip() if kind.lower() == "bearer" and value.strip() else None
