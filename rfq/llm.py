"""Single place for every Gemini call (Person A).

- Uses `google-genai` (in requirements.txt). Falls back to the old `google-generativeai` only if that is
  the one installed.
- The API key and model are set by the factory manager on the Settings page and stored in the local DB
  (rfq/settings.py). They are read on every call, so one key serves every page and every model, and a
  change applies at once. No .env file is used. An OS environment variable GEMINI_API_KEY / GEMINI_MODEL
  is only a fallback when nothing is saved in the admin panel.
- If there is no API key, or DEMO_MODE=1, callers must use cached / template results instead.
"""
from __future__ import annotations

import json
import os
import re

from rfq import settings

DEFAULT_MODEL = "gemini-3.5-flash-lite"


def model_name() -> str:
    return settings.get(settings.MODEL) or os.getenv("GEMINI_MODEL") or DEFAULT_MODEL


def api_key() -> str | None:
    key = (settings.get(settings.API_KEY) or os.getenv("GEMINI_API_KEY", "")).strip()
    return key or None


def key_source() -> str | None:
    """Where the key in use comes from: 'admin panel', 'environment' or None."""
    if settings.get(settings.API_KEY):
        return "admin panel"
    if os.getenv("GEMINI_API_KEY", "").strip():
        return "environment"
    return None


def check_key(key: str, model: str) -> tuple[bool, str]:
    """Make one tiny call with this key and model, before it is saved. Returns (ok, message)."""
    try:
        from google import genai

        client = genai.Client(api_key=key)  # keep a reference: a garbage-collected client closes itself
        text = client.models.generate_content(model=model, contents="Reply with OK").text
        return True, f"Gemini answered ({model}): {text.strip()[:40]}"
    except Exception as exc:  # bad key, unknown model, quota, network ...
        msg = str(exc)
        if "API key not valid" in msg or "UNAUTHENTICATED" in msg:
            return False, "Gemini rejected this API key."
        if "NOT_FOUND" in msg or "404" in msg:
            return False, f"Model '{model}' was not found for this key."
        if "503" in msg or "UNAVAILABLE" in msg:
            return False, "Gemini is overloaded right now (503). The key may be fine; try again in a minute."
        return False, msg[:300]


def available_models(key: str) -> list[str]:
    """Gemini models this key can use for generateContent (empty list if they can't be listed)."""
    try:
        from google import genai

        client = genai.Client(api_key=key)
        names = []
        for m in client.models.list():
            actions = getattr(m, "supported_actions", None) or []
            if "generateContent" in actions and "gemini" in m.name:
                names.append(m.name.removeprefix("models/"))
        return sorted(set(names))
    except Exception:
        return []


def demo_mode() -> bool:
    """True when Gemini must not be called (no key, or DEMO_MODE=1)."""
    return os.getenv("DEMO_MODE", "0") == "1" or api_key() is None


class GeminiError(RuntimeError):
    pass


def _parse_json(text: str) -> dict:
    text = text.strip()
    # Strip ```json fences if the model added them.
    fence = re.match(r"^```(?:json)?\s*(.*?)\s*```$", text, re.S)
    if fence:
        text = fence.group(1)
    try:
        return json.loads(text)
    except json.JSONDecodeError as exc:
        raise GeminiError(f"Gemini did not return valid JSON: {exc}") from exc


def generate_json(prompt: str, file_bytes: bytes | None = None, mime_type: str | None = None) -> dict:
    """Send a prompt (plus an optional PDF/image) and return the parsed JSON object."""
    key = api_key()
    if key is None:
        raise GeminiError("GEMINI_API_KEY is not set")

    try:  # current SDK
        from google import genai
        from google.genai import types

        client = genai.Client(api_key=key)
        parts = []
        if file_bytes is not None:
            parts.append(types.Part.from_bytes(data=file_bytes, mime_type=mime_type))
        parts.append(prompt)
        resp = client.models.generate_content(
            model=model_name(),
            contents=parts,
            config=types.GenerateContentConfig(response_mime_type="application/json", temperature=0),
        )
        return _parse_json(resp.text)
    except ImportError:
        pass
    except Exception as exc:  # quota, network, bad model name ...
        raise GeminiError(str(exc)) from exc

    try:  # fallback: old SDK, only if google-genai is not installed
        import google.generativeai as legacy

        legacy.configure(api_key=key)
        model = legacy.GenerativeModel(model_name())
        parts = []
        if file_bytes is not None:
            parts.append({"mime_type": mime_type, "data": file_bytes})
        parts.append(prompt)
        resp = model.generate_content(
            parts,
            generation_config={"response_mime_type": "application/json", "temperature": 0},
        )
        return _parse_json(resp.text)
    except ImportError as exc:
        raise GeminiError("No Gemini SDK installed (pip install google-genai)") from exc
    except GeminiError:
        raise
    except Exception as exc:
        raise GeminiError(str(exc)) from exc


def generate_text(prompt: str) -> str:
    """Plain-text generation (used for explanations)."""
    key = api_key()
    if key is None:
        raise GeminiError("GEMINI_API_KEY is not set")
    try:
        from google import genai

        client = genai.Client(api_key=key)
        return client.models.generate_content(model=model_name(), contents=prompt).text.strip()
    except ImportError:
        pass
    except Exception as exc:
        raise GeminiError(str(exc)) from exc
    try:
        import google.generativeai as legacy

        legacy.configure(api_key=key)
        return legacy.GenerativeModel(model_name()).generate_content(prompt).text.strip()
    except Exception as exc:
        raise GeminiError(str(exc)) from exc
