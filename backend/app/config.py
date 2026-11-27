"""Settings, read once from the environment.

With nothing set the server runs by itself for development: it issues its own
sign-in tokens, keeps accounts and maps in memory, and keeps uploaded files in
a local folder. Production sets the Supabase and pipeline variables below.
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Optional


DEV_AUTH_SECRET = "fortirl-dev-only-this-is-not-a-secret"
DEV_HOOK_SECRET = "fortirl-dev-only-this-is-not-a-hook-secret"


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
    pipeline_server_url: str             # where a local pipeline finds this server, to report back
    # --- camera positioning during a match
    loc_url: Optional[str]
    loc_token_secret: Optional[str]

    @classmethod
    def from_env(cls) -> "Config":
        e = os.environ.get
        supabase_url = e("SUPABASE_URL")
        return cls(
            auth_mode=e("AUTH_MODE", "supabase" if supabase_url else "dev"),
            dev_auth_secret=e("DEV_AUTH_SECRET", DEV_AUTH_SECRET),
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
            pipeline_hook_secret=e("PIPELINE_HOOK_SECRET", DEV_HOOK_SECRET),
            local_pipeline_cmd=e("LOCAL_PIPELINE_CMD"),
            pipeline_server_url=e("PIPELINE_SERVER_URL", "http://127.0.0.1:8000").rstrip("/"),
            loc_url=(e("LOC_URL") or "").rstrip("/") or None,
            loc_token_secret=e("LOC_TOKEN_SECRET"),
        )

    def problems(self) -> list[str]:
        """What is missing or unsafe in these settings. A development server
        (AUTH_MODE=dev) is allowed its built-in defaults; a server that signs
        real people in is not, and refuses to start until this list is empty."""
        out: list[str] = []
        if self.auth_mode not in ("dev", "supabase"):
            out.append(f"AUTH_MODE must be dev or supabase, not {self.auth_mode!r}")
        if self.storage not in ("local", "supabase"):
            out.append(f"STORAGE must be local or supabase, not {self.storage!r}")
        if self.pipeline not in ("none", "local", "modal"):
            out.append(f"PIPELINE must be none, local or modal, not {self.pipeline!r}")
        if self.pipeline == "local" and not self.local_pipeline_cmd:
            out.append("PIPELINE=local needs LOCAL_PIPELINE_CMD, the command that builds a map from a scan")
        if self.storage == "supabase" and not (self.supabase_url and self.supabase_service_key):
            out.append("STORAGE=supabase needs SUPABASE_URL and SUPABASE_SERVICE_KEY")
        if self.auth_mode == "supabase":
            if not self.supabase_url:
                out.append("AUTH_MODE=supabase needs SUPABASE_URL")
            if not self.supabase_anon_key:
                out.append("AUTH_MODE=supabase needs SUPABASE_ANON_KEY: the app signs people in with it")
            if not self.database_url:
                out.append("DATABASE_URL is not set, so accounts and maps would be lost at every restart")
            if self.pipeline_hook_secret == DEV_HOOK_SECRET:
                out.append("PIPELINE_HOOK_SECRET is still the development default, which anyone can read in the source")
            if self.loc_url and not self.loc_token_secret:
                out.append("LOC_URL is set without LOC_TOKEN_SECRET, so the positioning service could not tell players from strangers")
        return out
