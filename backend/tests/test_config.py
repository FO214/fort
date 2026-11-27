"""Settings: a development server runs on nothing; a production one refuses to start half-configured."""
from dataclasses import replace

import pytest
from fastapi.testclient import TestClient

from app import main
from app.api import Context
from app.config import Config


def clean(monkeypatch):
    for name in ("AUTH_MODE", "SUPABASE_URL", "SUPABASE_ANON_KEY", "SUPABASE_SERVICE_KEY", "SUPABASE_JWT_SECRET", "DATABASE_URL",
                 "STORAGE", "PIPELINE", "PIPELINE_HOOK_SECRET", "LOCAL_PIPELINE_CMD", "LOC_URL", "LOC_TOKEN_SECRET"):
        monkeypatch.delenv(name, raising=False)


def test_with_nothing_set_it_is_a_development_server_with_nothing_to_fix(monkeypatch):
    clean(monkeypatch)
    cfg = Config.from_env()
    assert (cfg.auth_mode, cfg.storage, cfg.pipeline) == ("dev", "local", "none")
    assert cfg.problems() == []


def test_supabase_settings_switch_everything_over_together(monkeypatch):
    clean(monkeypatch)
    monkeypatch.setenv("SUPABASE_URL", "https://abc.supabase.co/")
    monkeypatch.setenv("SUPABASE_ANON_KEY", "anon")
    monkeypatch.setenv("SUPABASE_SERVICE_KEY", "service")
    monkeypatch.setenv("DATABASE_URL", "postgresql://u:p@db/x")
    monkeypatch.setenv("PIPELINE_HOOK_SECRET", "a-long-random-string-nobody-else-has")
    monkeypatch.setenv("PIPELINE", "modal")
    monkeypatch.setenv("LOC_URL", "https://loc.example.test/")
    monkeypatch.setenv("LOC_TOKEN_SECRET", "another-long-random-string")
    cfg = Config.from_env()
    assert (cfg.auth_mode, cfg.storage, cfg.supabase_url, cfg.loc_url) == ("supabase", "supabase", "https://abc.supabase.co", "https://loc.example.test")
    assert cfg.problems() == []


def test_a_production_server_names_everything_it_is_missing(monkeypatch):
    clean(monkeypatch)
    monkeypatch.setenv("SUPABASE_URL", "https://abc.supabase.co")
    monkeypatch.setenv("LOC_URL", "https://loc.example.test")
    said = " | ".join(Config.from_env().problems())
    for needed in ("SUPABASE_ANON_KEY", "DATABASE_URL", "PIPELINE_HOOK_SECRET", "LOC_TOKEN_SECRET"):
        assert needed in said


def test_mistyped_choices_and_a_local_pipeline_with_no_command_are_caught(monkeypatch):
    clean(monkeypatch)
    cfg = replace(Config.from_env(), auth_mode="supa", storage="s3", pipeline="local")
    said = " | ".join(cfg.problems())
    assert "AUTH_MODE" in said and "STORAGE" in said and "LOCAL_PIPELINE_CMD" in said


def test_the_server_will_not_start_on_unusable_settings(monkeypatch, tmp_path):
    clean(monkeypatch)
    cfg = replace(Config.from_env(), storage_root=str(tmp_path), pipeline="local", local_pipeline_cmd=None)
    monkeypatch.setattr(main, "ctx", Context.from_config(replace(cfg, pipeline="none")))
    object.__setattr__(main.ctx, "cfg", cfg)
    with pytest.raises(RuntimeError, match="LOCAL_PIPELINE_CMD"):
        with TestClient(main.app):
            pass
