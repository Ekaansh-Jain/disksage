"""LLM providers — one code path, any OpenAI-compatible backend.

Groq, Gemini, and every common *local* runner (Ollama, LM Studio, llama.cpp,
Jan, LocalAI, text-generation-webui, GPT4All, …) all speak the OpenAI chat API,
so one standard-library HTTP request covers them all: we just swap the base
URL + model. "Supporting a local LLM" is therefore just pointing at the right
localhost port + model.

The provider is the one named in EPURA_PROVIDER, which `epura setup`
saves and --provider sets for one run. Without it, only a local server is
auto-detected: a Groq or Gemini key that happens to be set in the shell (for
another tool) is never used on its own, so nothing leaves the Mac unless the
user picked a cloud provider. EPURA_AI=off, which "No AI" in setup saves,
turns the AI off completely.

The tool works with NO provider at all — classify.py falls back to the
knowledge base and tags anything unknown as "review". The LLM only ever
improves labelling; it never gains delete authority (see safety.py).
"""

from __future__ import annotations

import json
import os
import socket
import ssl
import urllib.error
import urllib.request
from dataclasses import dataclass

from . import __version__

# The model is read from model_env when a request is made, not when this module
# loads: the user config (where `epura setup` saves it) is loaded later.
PROVIDERS = {
    "groq": {
        "base_url": "https://api.groq.com/openai/v1",
        "api_key_env": "GROQ_API_KEY",
        "model_env": "EPURA_GROQ_MODEL",
        "default_model": "openai/gpt-oss-20b",
    },
    "gemini": {
        "base_url": "https://generativelanguage.googleapis.com/v1beta/openai/",
        "api_key_env": "GEMINI_API_KEY",
        "model_env": "EPURA_GEMINI_MODEL",
        "default_model": "gemini-flash-latest",
    },
}

# Groq sits behind Cloudflare, which refuses Python's default User-Agent
# ("Python-urllib/3.x") with HTTP 403 "error code: 1010", whatever the key.
USER_AGENT = f"epura/{__version__} (+https://github.com/Ekaansh-Jain/disksage)"

# Common local OpenAI-compatible servers, by default port.
LOCAL_ENDPOINTS = [
    ("Ollama", "http://localhost:11434/v1"),
    ("LM Studio", "http://localhost:1234/v1"),
    ("llama.cpp / LocalAI", "http://localhost:8080/v1"),
    ("Jan", "http://localhost:1337/v1"),
    ("text-generation-webui", "http://localhost:5000/v1"),
    ("GPT4All", "http://localhost:4891/v1"),
]


def list_models(base_url: str, timeout: float = 1.5) -> list[str]:
    """Return the model ids a local/remote OpenAI server advertises (or [])."""
    try:
        url = base_url.rstrip("/") + "/models"
        req = urllib.request.Request(url, headers={"Authorization": "Bearer local",
                                                   "User-Agent": USER_AGENT})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            data = json.load(r)
        return [m.get("id") for m in data.get("data", []) if m.get("id")]
    except Exception:
        return []


def detect_local_servers(timeout: float = 1.0) -> list[dict]:
    """Probe the common local ports in parallel; return the ones that answer,
    each as {name, base_url, models}. Used by `setup` and `doctor`."""
    from concurrent.futures import ThreadPoolExecutor

    def probe(item):
        name, base = item
        models = list_models(base, timeout=timeout)
        return {"name": name, "base_url": base, "models": models} if models else None

    with ThreadPoolExecutor(max_workers=len(LOCAL_ENDPOINTS)) as ex:
        results = list(ex.map(probe, LOCAL_ENDPOINTS))
    return [r for r in results if r]


_LOCAL_CACHE: object = "__unset__"


def _detect_local_cached() -> list[dict]:
    global _LOCAL_CACHE
    if _LOCAL_CACHE == "__unset__":
        _LOCAL_CACHE = detect_local_servers()
    return _LOCAL_CACHE  # type: ignore[return-value]


def _resolve_local() -> dict | None:
    """Configured local server (fast path), else a cached auto-detect."""
    base = os.environ.get("EPURA_LOCAL_BASE_URL") or os.environ.get("LMSTUDIO_BASE_URL")
    model = os.environ.get("EPURA_LOCAL_MODEL")
    if base:
        if not model:
            found = list_models(base)
            model = found[0] if found else None
        if model:
            return {"name": "local", "base_url": base, "api_key": "local", "model": model}
        return None
    for s in _detect_local_cached():
        if s["models"]:
            return {"name": "local", "base_url": s["base_url"],
                    "api_key": "local", "model": s["models"][0]}
    return None


# "No AI" in setup saves EPURA_AI=off; a hand-edited file may say false, 0 or no.
_OFF_VALUES = {"off", "0", "false", "no", "none"}


def ai_off() -> bool:
    """True when the user chose "No AI": nothing is sent anywhere, even if a
    local server is running or a key is set."""
    return os.environ.get("EPURA_AI", "").strip().lower() in _OFF_VALUES


def resolve() -> dict | None:
    """The provider the user chose, else a local server; None if neither."""
    if ai_off():
        return None
    chosen = os.environ.get("EPURA_PROVIDER", "").strip().lower()
    if chosen in ("", "local"):
        return _resolve_local()
    p = PROVIDERS.get(chosen)
    if p is None:
        return None
    key = os.environ.get(p["api_key_env"], "")
    if not key:
        return None
    model = os.environ.get(p["model_env"], "").strip() or p["default_model"]
    return {"name": chosen, "base_url": p["base_url"], "api_key": key, "model": model}


def describe() -> str:
    if ai_off():
        return "off (built-in list only)"
    cfg = resolve()
    return f"{cfg['name']} ({cfg['model']})" if cfg else "none (knowledge base only)"


def current() -> dict:
    """The saved choice, for a settings screen to start from. Whether there's a
    key, never the key itself."""
    chosen = os.environ.get("EPURA_PROVIDER", "").strip().lower()
    cfg = resolve()
    provider = "off" if ai_off() else chosen or (cfg["name"] if cfg else "off")
    p = PROVIDERS.get(provider)
    return {"provider": provider if p or provider == "local" else "off",
            "url": (cfg or {}).get("base_url", "") if provider == "local" else "",
            "model": (cfg or {}).get("model", ""),
            "saved": bool(p and os.environ.get(p["api_key_env"])),
            "works": cfg is not None}


@dataclass
class LLMResult:
    content: str | None = None
    error: str | None = None      # human-friendly reason when the call failed


def _ssl_context() -> ssl.SSLContext:
    """Python from python.org (and uv-managed Pythons) may not find macOS's
    certificates, so prefer certifi's bundle when it's installed."""
    try:
        import certifi
    except ImportError:
        return ssl.create_default_context()
    return ssl.create_default_context(cafile=certifi.where())


def _http_error(code: int, body: bytes = b"") -> str:
    # A firewall in front of the API (Cloudflare's "error code: 1010") answers
    # 403 without looking at the key: saying "key rejected" sends people to
    # re-paste a key that was fine.
    if code == 403 and b"error code" in body[:200].lower():
        return "the provider's firewall refused the request (your key wasn't checked)"
    return {
        401: "the API key was rejected — check it with `epura setup`",
        403: "the API key was rejected — check it with `epura setup`",
        404: "the configured model or endpoint wasn't found for this provider",
        429: "rate limited by the provider — try again in a moment",
    }.get(code, f"the AI service returned HTTP {code}")


def chat_json(system: str, user: str, timeout: float = 30.0) -> LLMResult:
    """Send one chat request. Returns an LLMResult with either content or a
    human-friendly error — never raises.

    One OpenAI-compatible POST with the standard library, so there's no SDK
    (and none of its compiled dependencies) to install."""
    cfg = resolve()
    if not cfg:
        return LLMResult(error="no AI provider configured")

    url = cfg["base_url"].rstrip("/") + "/chat/completions"
    body = {
        "model": cfg["model"],
        "temperature": 0,
        "messages": [{"role": "system", "content": system},
                     {"role": "user", "content": user}],
        "response_format": {"type": "json_object"},
    }
    context = _ssl_context() if url.startswith("https://") else None
    for _ in range(2):
        req = urllib.request.Request(
            url, data=json.dumps(body).encode(), method="POST",
            headers={"Content-Type": "application/json", "User-Agent": USER_AGENT,
                     "Authorization": f"Bearer {cfg['api_key']}"})
        try:
            with urllib.request.urlopen(req, timeout=timeout, context=context) as resp:
                data = json.load(resp)
            return LLMResult(content=data["choices"][0]["message"]["content"])
        except urllib.error.HTTPError as exc:
            # Some local servers reject response_format — retry once without it.
            if exc.code in (400, 422) and "response_format" in body:
                del body["response_format"]
                continue
            try:
                body_text = exc.read(512)
            except Exception:
                body_text = b""
            return LLMResult(error=_http_error(exc.code, body_text))
        except (TimeoutError, socket.timeout):
            return LLMResult(error="the AI request timed out")
        except (urllib.error.URLError, OSError):
            return LLMResult(error="can't reach the AI service — check your connection")
        except (KeyError, IndexError, TypeError, ValueError):
            return LLMResult(error="the AI returned a response epura couldn't read")
    return LLMResult(error="the AI request failed")
