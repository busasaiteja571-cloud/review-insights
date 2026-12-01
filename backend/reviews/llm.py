"""Tiny provider-agnostic LLM client (stdlib only). Picks the provider from whichever standard key is set."""
import json
import os
import re
import time
import urllib.error
import urllib.request

# (env key, default model, label)
PROVIDERS = [
    ("GEMINI_API_KEY", "gemini-2.0-flash", "gemini"),
    ("GROQ_API_KEY", "llama-3.3-70b-versatile", "groq"),
    ("OPENAI_API_KEY", "gpt-4o-mini", "openai"),
    ("ANTHROPIC_API_KEY", "claude-3-5-haiku-latest", "anthropic"),
]


class LLMError(Exception):
    pass


def provider():
    """Return (label, key, model) for the first configured provider, or None."""
    for env, default_model, label in PROVIDERS:
        key = os.environ.get(env, "").strip()
        if key:
            return label, key, os.environ.get("LLM_MODEL", "").strip() or default_model
    return None


def is_configured():
    return provider() is not None


def _post(url, headers, body):
    req = urllib.request.Request(url, data=json.dumps(body).encode(), headers={"Content-Type": "application/json", **headers})
    with urllib.request.urlopen(req, timeout=90) as r:
        return json.loads(r.read())


def _call_once(system, user, label, key, model):
    if label == "gemini":
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
        d = _post(url, {"x-goog-api-key": key}, {
            "systemInstruction": {"parts": [{"text": system}]},
            "contents": [{"role": "user", "parts": [{"text": user}]}],
            "generationConfig": {"responseMimeType": "application/json", "temperature": 0},
        })
        return d["candidates"][0]["content"]["parts"][0]["text"]
    if label in ("openai", "groq"):
        url = ("https://api.openai.com/v1/chat/completions" if label == "openai"
               else "https://api.groq.com/openai/v1/chat/completions")
        d = _post(url, {"Authorization": f"Bearer {key}"}, {
            "model": model, "temperature": 0, "response_format": {"type": "json_object"},
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
        })
        return d["choices"][0]["message"]["content"]
    if label == "anthropic":
        d = _post("https://api.anthropic.com/v1/messages", {"x-api-key": key, "anthropic-version": "2023-06-01"}, {
            "model": model, "max_tokens": 4096, "temperature": 0, "system": system,
            "messages": [{"role": "user", "content": user}, {"role": "assistant", "content": "{"}],
        })
        return "{" + d["content"][0]["text"]  # we prefilled "{"
    raise LLMError(f"unknown provider {label}")


def ask_json(system, user, retries=4):
    """Call the LLM and return parsed JSON. Retries on rate limits / bad JSON with backoff."""
    p = provider()
    if not p:
        raise LLMError("No LLM key configured")
    label, key, model = p
    last = None
    for attempt in range(retries):
        try:
            return extract_json(_call_once(system, user, label, key, model))
        except urllib.error.HTTPError as e:
            last = f"HTTP {e.code}: {e.read()[:200]!r}"
            if e.code in (400, 401, 403, 404):  # won't fix itself by retrying
                raise LLMError(last)
        except (urllib.error.URLError, TimeoutError, ValueError, KeyError, IndexError) as e:
            last = str(e)
        time.sleep(2 ** attempt * 2)  # 2s, 4s, 8s ... good enough for free-tier limits
    raise LLMError(f"LLM failed after {retries} attempts: {last}")


def extract_json(text):
    """Parse JSON even if the model wrapped it in ```fences``` or added chatter."""
    text = text.strip()
    try:
        return json.loads(text)
    except ValueError:
        m = re.search(r"\{.*\}", text, re.S)
        if not m:
            raise ValueError("no JSON object in response")
        return json.loads(m.group(0))
