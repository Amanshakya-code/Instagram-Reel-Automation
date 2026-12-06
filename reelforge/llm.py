"""Claude wrapper: JSON-schema-constrained calls with an offline fallback hook.

Every stage calls `ask_json(system, prompt, schema, fallback=...)`. With credentials the
call goes to Claude using structured outputs, so the reply always matches the schema.
Without credentials (or on an API error) the stage's own template fallback runs, so the
pipeline still completes end-to-end and the dashboard shows "offline mode".
"""
from __future__ import annotations

import json
import logging
from typing import Callable

from . import config

log = logging.getLogger("reelforge.llm")

_client = None
_client_err: str | None = None


def _get_client():
    global _client, _client_err
    if _client is not None or _client_err:
        return _client
    from pathlib import Path

    has_env = config.env("ANTHROPIC_API_KEY") or config.env("ANTHROPIC_AUTH_TOKEN")
    has_profile = (Path.home() / ".config" / "anthropic").exists()
    if not (has_env or has_profile):
        _client_err = "no credentials (set ANTHROPIC_API_KEY in .env, or run `ant auth login`)"
        log.warning("Claude unavailable, using offline templates: %s", _client_err)
        return None
    try:
        import anthropic

        # Zero-arg client: picks up ANTHROPIC_API_KEY, or an `ant auth login` profile.
        _client = anthropic.Anthropic(max_retries=2, timeout=300)
        if not has_env:
            # Probe the profile once so a broken sign-in is detected up front, not mid-run.
            _client.with_options(timeout=20, max_retries=0).models.retrieve(config.load()["llm"]["model"])
    except Exception as e:  # no credentials / no network
        _client, _client_err = None, f"{type(e).__name__}: {e}"
        log.warning("Claude unavailable, using offline templates: %s", _client_err)
    return _client


def available() -> bool:
    return _get_client() is not None


def status() -> dict:
    ok = available()
    return {"online": ok, "model": config.load()["llm"]["model"], "error": None if ok else _client_err}


def reset():
    global _client, _client_err
    _client, _client_err = None, None


def ask_json(system: str, prompt: str, schema: dict, fallback: Callable[[], dict],
             max_tokens: int = 16000) -> tuple[dict, str]:
    """Returns (data, source) where source is 'claude' or 'offline'."""
    client = _get_client()
    if client is None:
        return fallback(), "offline"

    import anthropic

    cfg = config.load()["llm"]
    try:
        resp = client.beta.messages.create(
            model=cfg["model"],
            max_tokens=max_tokens,
            system=system,
            messages=[{"role": "user", "content": prompt}],
            output_config={
                "effort": cfg.get("effort", "medium"),
                "format": {"type": "json_schema", "schema": schema},
            },
            # If a safety classifier declines, the API re-runs on a fallback model.
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
        )
        if resp.stop_reason == "refusal":
            log.warning("Claude declined the request; using offline template")
            return fallback(), "offline"
        if resp.stop_reason == "max_tokens":
            raise RuntimeError("response truncated at max_tokens")
        text = "".join(b.text for b in resp.content if getattr(b, "type", "") == "text")
        return json.loads(text), "claude"
    except anthropic.AuthenticationError as e:
        global _client, _client_err
        _client, _client_err = None, f"auth failed: {e}"
        log.error("Claude auth failed; switching to offline mode")
    except anthropic.RateLimitError as e:
        log.error("Claude rate limited: %s", e)
    except anthropic.APIStatusError as e:
        log.error("Claude API error %s: %s", e.status_code, e)
    except anthropic.APIConnectionError as e:
        log.error("Claude connection error: %s", e)
    except (json.JSONDecodeError, RuntimeError) as e:
        log.error("Bad Claude response: %s", e)
    return fallback(), "offline"
