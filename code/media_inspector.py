"""Bounded, disk-cached multimodal inspection for local creative images and videos."""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

from google import genai
from google.genai import types

from code.config import CACHE_DIR, DATASET_DIR, get_google_api_key, get_model_name


_CACHE_FILE: Path = CACHE_DIR / "media_cache.json"


def _load_cache() -> dict[str, dict[str, Any]]:
    if _CACHE_FILE.exists():
        return json.loads(_CACHE_FILE.read_text(encoding="utf-8"))
    return {}


def _save_cache(cache: dict[str, dict[str, Any]]) -> None:
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    _CACHE_FILE.write_text(json.dumps(cache, indent=2), encoding="utf-8")


def inspect_media_asset(media_path: str, *, context_hint: str = "") -> dict[str, Any]:
    """Inspect a local .jpg or .mp4 creative asset using Gemini, with disk caching."""
    if not media_path:
        return {"media_path": "", "status": "no_media", "summary": "Text-only ad (no media file)."}

    cache = _load_cache()
    if media_path in cache:
        return cache[media_path]

    full_path = DATASET_DIR / media_path
    if not full_path.exists():
        return {
            "media_path": media_path,
            "status": "missing_file",
            "summary": f"Media file not found at {full_path}.",
        }

    api_key = get_google_api_key(required=True)
    client = genai.Client(api_key=api_key)
    model_name = get_model_name()
    ext = full_path.suffix.lower()

    if ext in {".jpg", ".jpeg", ".png", ".webp"}:
        mime = "image/jpeg" if ext in {".jpg", ".jpeg"} else f"image/{ext.lstrip('.')}"
        prompt = (
            "Describe this ad image concisely for a marketing analyst: "
            "(1) main subject and background, (2) any visible text/headline/offer/CTA, "
            "(3) product visibility and framing. Do not invent details."
        )
        if context_hint:
            prompt += f"\nContext: {context_hint}"
        part = types.Part.from_bytes(data=full_path.read_bytes(), mime_type=mime)
        resp = client.models.generate_content(model=model_name, contents=[part, prompt])
        text = resp.text or ""
    elif ext == ".mp4":
        uploaded = client.files.upload(file=str(full_path))
        while uploaded.state.name == "PROCESSING":
            time.sleep(1.5)
            uploaded = client.files.get(name=uploaded.name)
        prompt = (
            "Describe this ad video with MM:SS–MM:SS timestamps from 00:00: "
            "(1) opening hook (first 3 seconds), (2) when the product/app demo appears, "
            "(3) on-screen text, audio/voiceover cues, and CTA. Do not invent details."
        )
        if context_hint:
            prompt += f"\nContext: {context_hint}"
        resp = client.models.generate_content(model=model_name, contents=[uploaded, prompt])
        text = resp.text or ""
    else:
        return {
            "media_path": media_path,
            "status": "unsupported_format",
            "summary": f"Unsupported media extension: {ext}",
        }

    result = {"media_path": media_path, "status": "inspected", "summary": text.strip()}
    cache[media_path] = result
    _save_cache(cache)
    return result
