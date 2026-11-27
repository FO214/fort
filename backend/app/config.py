"""Settings, read once from the environment.

With nothing set the server runs by itself for development: it issues its own
sign-in tokens, keeps accounts and maps in memory, and keeps uploaded files in
a local folder. Production sets the Supabase and pipeline variables below.
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Optional


@dataclass(frozen=True)
class Config:
    # --- who is signed in
    auth_mode: str                       # "dev": this server issues tokens. "supabase": it checks Supabase's.
    dev_auth_secret: str
    supabase_url: Optional[str]
    supabase_jwt_secret: Optional[str]   # only for projects still on the legacy shared secret
    supabase_anon_key: Optional[str]     # the project's public key; handed to the app so it can sign people in
    # --- accounts, scans and maps
    database_url: Optional[str]          # Postgres (Supabase's). Unset: kept in memory, lost on restart.
    # --- uploaded scans and the pipeline's output
    storage: str                         # "local" or "supabase"
    storage_root: str
    supabase_service_key: Optional[str]
    supabase_bucket: str
    public_url: str                      # how phones reach this server, for links to local files
    # --- the mapping pipeline
    pipeline: str                        # "none", "local" (a process on this machine) or "modal"
    pipeline_hook_secret: str
    local_pipeline_cmd: Optional[str]
    # --- camera positioning during a match
    loc_url: Optional[str]
    loc_token_secret: Optional[str]

    @classmethod
    def from_env(cls) -> "Config":
        e = os.environ.get
        supabase_url = e("SUPABASE_URL")
        return cls(
            auth_mode=e("AUTH_MODE", "supabase" if supabase_url else "dev"),
            dev_auth_secret=e("DEV_AUTH_SECRET", "fortirl-dev-only-this-is-not-a-secret"),
            supabase_url=supabase_url.rstrip("/") if supabase_url else None,
            supabase_jwt_secret=e("SUPABASE_JWT_SECRET"),
            supabase_anon_key=e("SUPABASE_ANON_KEY"),
            database_url=e("DATABASE_URL"),
            storage=e("STORAGE", "supabase" if e("SUPABASE_SERVICE_KEY") else "local"),
            storage_root=e("STORAGE_ROOT", os.path.join(os.getcwd(), "var", "storage")),
            supabase_service_key=e("SUPABASE_SERVICE_KEY"),
            supabase_bucket=e("SUPABASE_BUCKET", "fortirl"),
            public_url=e("PUBLIC_URL", "http://localhost:8000").rstrip("/"),
            pipeline=e("PIPELINE", "none"),
            pipeline_hook_secret=e("PIPELINE_HOOK_SECRET", "fortirl-dev-only-this-is-not-a-hook-secret"),
            local_pipeline_cmd=e("LOCAL_PIPELINE_CMD"),
            loc_url=(e("LOC_URL") or "").rstrip("/") or None,
            loc_token_secret=e("LOC_TOKEN_SECRET"),
        )
