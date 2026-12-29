"""Single place for every Gemini call.

- Uses `google-genai` (in requirements.txt). Falls back to the old `google-generativeai` only if that is
  the one installed.
- The API key belongs to the app, not to a user: GEMINI_API_KEY (and optionally GEMINI_MODEL) in the git-ignored
  .streamlit/secrets.toml, which Streamlit loads into the environment at startup (see secrets.toml.example).
  A real environment variable or a host's "Secrets" box works the same way.
- If there is no API key, or DEMO_MODE=1, callers must use cached / template results instead.
"""
from __future__ import annotations

import json
import os
import re

DEFAULT_MODEL = "gemini-3.5-flash-lite"
TIMEOUT_S = 20      # give up after this, so a page never hangs: callers then use their standard wording


def model_name() -> str:
    return os.getenv("GEMINI_MODEL", "").strip() or DEFAULT_MODEL


def api_key() -> str | None:
    return os.getenv("GEMINI_API_KEY", "").strip() or None


def _client(key: str):
    from google import genai
    from google.genai import types
    return genai.Client(api_key=key, http_options=types.HttpOptions(timeout=TIMEOUT_S * 1000))


def check_key(key: str, model: str) -> tuple[bool, str]:
    """Make one tiny call with this key and model. Returns (ok, message)."""
    try:
        client = _client(key)  # keep a reference: a garbage-collected client closes itself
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
        from google.genai import types

        client = _client(key)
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
        client = _client(key)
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
