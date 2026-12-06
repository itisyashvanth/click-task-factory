"""Model access with structured outputs, a record/replay cache, and usage metering.

Every model response is validated against a Pydantic schema. Responses are
cached on disk by a hash of (model, system, messages, schema), so a judge can
re-run the whole pipeline offline with TF_LLM_MODE=replay and no API key.

Modes (env TF_LLM_MODE):
  auto    (default) use the cache when present, otherwise call the model and record
  replay  never call the model; fail if a response is missing from the cache
  live    always call the model (and refresh the cache)

Backends (env TF_LLM_BACKEND, or [models].backend in config/factory.toml):
  claude-code    headless Claude Code CLI (`claude -p --json-schema ...`), which
                 uses the developer's Claude plan login. No API key needed.
  anthropic-api  Anthropic Messages API via the official SDK (ANTHROPIC_API_KEY).
Both send the same system prompt, user prompt and JSON schema, and both results
are validated against the same Pydantic model, so the backends are interchangeable.
"""

from __future__ import annotations

import copy
import hashlib
import json
import re
import os
import time
from pathlib import Path
from typing import TypeVar

from pydantic import BaseModel, ValidationError

from .util import log

T = TypeVar("T", bound=BaseModel)

USAGE: list[dict] = []


class LLMError(RuntimeError):
    pass


def strict_schema(model: type[BaseModel]) -> dict:
    """Pydantic JSON schema -> strict structured-output schema.

    Inlines $refs, sets additionalProperties=false and makes every property
    required (optional fields must be expressed with defaults in the prompt).
    """
    schema = model.model_json_schema()
    defs = schema.pop("$defs", {})

    def resolve(node, is_properties_map: bool = False):
        if isinstance(node, dict):
            if is_properties_map:
                # Keys here are field NAMES (a field may be called "title"); keep them all.
                return {k: resolve(v) for k, v in node.items()}
            if "$ref" in node:
                name = node["$ref"].split("/")[-1]
                return resolve(copy.deepcopy(defs[name]))
            out = {
                k: resolve(v, is_properties_map=(k == "properties"))
                for k, v in node.items()
                if k not in ("title", "default")  # schema annotations, not field names
            }
            if out.get("type") == "object" and "properties" in out:
                out["additionalProperties"] = False
                out["required"] = list(out["properties"].keys())
            return out
        if isinstance(node, list):
            return [resolve(x) for x in node]
        return node

    return resolve(schema)


class LLM:
    def __init__(self, cache_dir: Path, mode: str | None = None, backend: str | None = None):
        self.cache_dir = cache_dir
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.mode = (mode or os.environ.get("TF_LLM_MODE", "auto")).lower()
        self.backend = (os.environ.get("TF_LLM_BACKEND") or backend or "claude-code").lower()
        if self.backend not in ("claude-code", "anthropic-api"):
            raise ValueError(f"unknown TF_LLM_BACKEND {self.backend!r}")
        self._client = None
        self._fallbacks_supported = True

    @property
    def client(self):
        if self._client is None:
            import anthropic  # imported lazily so replay mode needs no credentials

            self._client = anthropic.Anthropic(timeout=900.0, max_retries=4)
        return self._client

    def _key(self, model: str, system: str, user: str, schema: dict) -> str:
        blob = json.dumps({"m": model, "s": system, "u": user, "schema": schema}, sort_keys=True)
        return hashlib.sha256(blob.encode()).hexdigest()[:32]

    def structured(
        self,
        *,
        stage: str,
        model: str,
        system: str,
        user: str,
        output: type[T],
        effort: str = "high",
        max_tokens: int = 16000,
    ) -> T:
        schema = strict_schema(output)
        key = self._key(model, system, user, schema)
        path = self.cache_dir / f"{stage}-{key}.json"

        if self.mode in ("auto", "replay") and path.exists():
            data = json.loads(path.read_text())
            USAGE.append({"stage": stage, "model": model, "cached": True, **data.get("usage", {})})
            return output.model_validate(data["output"])
        if self.mode == "replay":
            raise LLMError(f"replay mode: no cached response for stage {stage} ({path.name})")

        call = self._call_claude_code if self.backend == "claude-code" else self._call
        last: Exception | None = None
        attempt, waits = 0, 0
        while attempt < 2:
            try:
                text, usage = call(model, system, user, schema, effort, max_tokens)
                parsed = output.model_validate_json(text)
                break
            except ValidationError as e:
                last = LLMError(f"{stage}: response failed schema validation: {e}")
            except LLMError as e:
                last = e
                wait = usage_limit_wait(str(e))
                if wait is not None and waits < 3 and os.environ.get("TF_WAIT_ON_LIMIT", "1") != "0":
                    waits += 1      # a plan usage limit is not the model failing: wait, then retry
                    log.warning("  %s: usage limit reached; waiting %.0f min for the reset "
                                "(TF_WAIT_ON_LIMIT=0 to fail instead)", stage, wait / 60)
                    time.sleep(wait)
                    continue
            attempt += 1
            log.warning("  %s attempt %d failed: %s", stage, attempt, str(last)[:300])
        else:
            raise last  # type: ignore[misc]
        path.write_text(json.dumps({
            "stage": stage, "model": model, "backend": self.backend, "usage": usage,
            "system": system, "user": user, "output": parsed.model_dump(),
        }, indent=1))
        USAGE.append({"stage": stage, "model": model, "cached": False, **usage})
        return parsed

    def _call_claude_code(self, model, system, user, schema, effort, max_tokens) -> tuple[str, dict]:
        """One headless Claude Code turn with no tools, no settings, no MCP, no session."""
        import shutil
        import subprocess
        import tempfile

        exe = shutil.which("claude") or str(Path.home() / ".local/bin/claude")
        cmd = [
            exe, "-p",
            "--output-format", "json",
            "--json-schema", json.dumps(schema),
            "--model", model,
            "--effort", effort,
            "--system-prompt", system,
            "--tools", "",
            "--strict-mcp-config",
            "--setting-sources", "",
            "--no-session-persistence",
        ]
        env = {k: v for k, v in os.environ.items()
               if k not in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN")}  # use the plan login
        env["CLAUDE_CODE_MAX_OUTPUT_TOKENS"] = str(max(max_tokens, 32000))
        t0 = time.time()
        with tempfile.TemporaryDirectory(prefix="tf-cc-") as cwd:  # empty dir: no project context
            try:
                proc = subprocess.run(cmd, input=user, capture_output=True, text=True,
                                      cwd=cwd, env=env, timeout=1800)
            except subprocess.TimeoutExpired as e:
                raise LLMError("claude CLI timed out after 30 minutes") from e
        try:
            data = json.loads(proc.stdout)
        except json.JSONDecodeError as e:
            raise LLMError(f"claude CLI returned non-JSON (exit {proc.returncode}): "
                           f"{proc.stdout[-500:]} {proc.stderr[-500:]}") from e
        if data.get("is_error") or data.get("subtype") != "success":
            raise LLMError(f"claude CLI error: {data.get('subtype')} {str(data.get('result'))[:500]}")
        out = data.get("structured_output")
        if out is None:
            raise LLMError("claude CLI returned no structured_output")
        u = data.get("usage") or {}
        usage = {
            "input_tokens": (u.get("input_tokens") or 0) + (u.get("cache_read_input_tokens") or 0)
                            + (u.get("cache_creation_input_tokens") or 0),
            "output_tokens": u.get("output_tokens") or 0,
            "seconds": round(time.time() - t0, 1),
            "served_by": ",".join((data.get("modelUsage") or {}).keys()) or model,
            "reported_cost_usd": data.get("total_cost_usd"),
        }
        log.info("  model %s (claude-code): %d in / %d out tokens, %.0fs",
                 usage["served_by"], usage["input_tokens"], usage["output_tokens"], usage["seconds"])
        return json.dumps(out), usage

    def _call(self, model, system, user, schema, effort, max_tokens) -> tuple[str, dict]:
        import anthropic

        kwargs = dict(
            model=model,
            max_tokens=max_tokens,
            system=system,
            messages=[{"role": "user", "content": user}],
            output_config={"effort": effort, "format": {"type": "json_schema", "schema": schema}},
        )
        t0 = time.time()
        try:
            if self._fallbacks_supported:
                try:
                    resp = self.client.beta.messages.create(
                        betas=["server-side-fallback-2026-07-01"], fallbacks="default", **kwargs
                    )
                except anthropic.BadRequestError as e:
                    if "fallback" not in str(e).lower():
                        raise
                    log.warning("server-side fallbacks unavailable; continuing without them")
                    self._fallbacks_supported = False
                    resp = self.client.messages.create(**kwargs)
            else:
                resp = self.client.messages.create(**kwargs)
        except anthropic.RateLimitError as e:
            raise LLMError(f"rate limited after retries: {e}") from e
        except anthropic.APIStatusError as e:
            raise LLMError(f"API error {e.status_code}: {e}") from e
        except anthropic.APIConnectionError as e:
            raise LLMError(f"could not reach the API: {e}") from e

        if resp.stop_reason == "refusal":
            raise LLMError(f"model declined: {getattr(resp, 'stop_details', None)}")
        if resp.stop_reason == "max_tokens":
            raise LLMError("response hit max_tokens before completing")
        text = next((b.text for b in resp.content if getattr(b, "type", "") == "text"), "")
        u = resp.usage
        usage = {
            "input_tokens": getattr(u, "input_tokens", 0) or 0,
            "output_tokens": getattr(u, "output_tokens", 0) or 0,
            "seconds": round(time.time() - t0, 1),
            "served_by": getattr(resp, "model", model),
        }
        log.info("  model %s: %d in / %d out tokens, %.0fs",
                 usage["served_by"], usage["input_tokens"], usage["output_tokens"], usage["seconds"])
        return text, usage


def usage_cost(entries: list[dict]) -> dict:
    """Generation cost of a set of calls. Cached calls count at their original
    recorded cost: replaying is free, but the number reports what producing the
    task cost."""
    return {
        "calls": len(entries),
        "input_tokens": sum(u.get("input_tokens", 0) for u in entries),
        "output_tokens": sum(u.get("output_tokens", 0) for u in entries),
        "model_seconds": round(sum(u.get("seconds", 0) for u in entries), 1),
        "cost_usd": round(sum(u.get("reported_cost_usd", 0) or 0 for u in entries), 4),
        "cost_complete": all("reported_cost_usd" in u for u in entries),
    }


def usage_summary() -> dict:
    live = [u for u in USAGE if not u.get("cached")]
    return {
        "calls_total": len(USAGE),
        "calls_live": len(live),
        "calls_cached": len(USAGE) - len(live),
        "input_tokens": sum(u.get("input_tokens", 0) for u in live),
        "output_tokens": sum(u.get("output_tokens", 0) for u in live),
        "by_stage": {s: sum(1 for u in USAGE if u["stage"] == s) for s in sorted({u["stage"] for u in USAGE})},
        "original_cost": usage_cost(USAGE),
    }


_RESET = re.compile(r"(?:hit your|reached your)[^\n]*?limit[^\n]*?resets\s+(\d{1,2})(?::(\d{2}))?\s*(am|pm)", re.I)


def usage_limit_wait(message: str, now: float | None = None) -> float | None:
    """Seconds until a Claude plan usage limit resets (+2 min), parsed from the CLI's
    "You've hit your 5-hour limit · resets 3:40am" message; None if it is not one."""
    import datetime as dt
    m = _RESET.search(message)
    if not m:
        return None
    hour = int(m.group(1)) % 12 + (12 if m.group(3).lower() == "pm" else 0)
    minute = int(m.group(2) or 0)
    cur = dt.datetime.fromtimestamp(now if now is not None else time.time())
    reset = cur.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if reset <= cur:
        reset += dt.timedelta(days=1)
    return min((reset - cur).total_seconds() + 120, 6 * 3600)
