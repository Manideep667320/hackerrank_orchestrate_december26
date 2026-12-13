"""Cached Gemini 2.5 Flash multimodal & structured-synthesis client with token/cost tracking."""

from __future__ import annotations

import json
import os
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
from google import genai
from google.genai import types

# Gemini 2.5 Flash standard list pricing (USD per 1M tokens)
INPUT_PRICE_PER_M = 0.15
OUTPUT_PRICE_PER_M = 0.60


@dataclass
class ModelUsageBucket:
    purpose: str
    model: str
    calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0

    @property
    def total_tokens(self) -> int:
        return self.input_tokens + self.output_tokens

    @property
    def estimated_cost_usd(self) -> float:
        return (self.input_tokens / 1_000_000) * INPUT_PRICE_PER_M + (
            self.output_tokens / 1_000_000
        ) * OUTPUT_PRICE_PER_M


class UsageTracker:
    """Thread-safe token and cost tracker across media and case synthesis calls."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.buckets: dict[str, ModelUsageBucket] = {}

    def record(self, purpose: str, model: str, input_tokens: int, output_tokens: int) -> None:
        with self._lock:
            if purpose not in self.buckets:
                self.buckets[purpose] = ModelUsageBucket(purpose=purpose, model=model)
            b = self.buckets[purpose]
            b.calls += 1
            b.input_tokens += int(input_tokens or 0)
            b.output_tokens += int(output_tokens or 0)

    def totals(self) -> dict[str, Any]:
        with self._lock:
            calls = sum(b.calls for b in self.buckets.values())
            inp = sum(b.input_tokens for b in self.buckets.values())
            out = sum(b.output_tokens for b in self.buckets.values())
            cost = sum(b.estimated_cost_usd for b in self.buckets.values())
            return {
                "calls": calls,
                "input_tokens": inp,
                "output_tokens": out,
                "total_tokens": inp + out,
                "estimated_cost_usd": round(cost, 6),
            }


class GeminiClient:
    """Wrapper around google-genai with disk caching and thread-safe usage accounting."""

    def __init__(
        self,
        dataset_dir: Path,
        cache_dir: Path,
        model: str = "gemini-2.5-flash",
    ) -> None:
        load_dotenv()
        api_key = os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY")
        if not api_key:
            raise RuntimeError("GEMINI_API_KEY or GOOGLE_API_KEY not found in environment/.env")
        self.client = genai.Client(api_key=api_key)
        self.dataset_dir = dataset_dir
        self.cache_dir = cache_dir
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.model = model
        self.usage = UsageTracker()
        self._cache_lock = threading.Lock()
        self._media_cache_path = self.cache_dir / "media_cache.json"
        self._case_cache_path = self.cache_dir / "case_cache.json"
        self._media_cache: dict[str, str] = self._load_json(self._media_cache_path)
        self._case_cache: dict[str, dict[str, Any]] = self._load_json(self._case_cache_path)
        self._daily_quota_exhausted = False

    @staticmethod
    def _load_json(path: Path) -> dict[str, Any]:
        if path.exists():
            try:
                return json.loads(path.read_text(encoding="utf-8"))
            except Exception:
                return {}
        return {}

    def flush_caches(self) -> None:
        with self._cache_lock:
            self._media_cache_path.write_text(
                json.dumps(self._media_cache, indent=2, ensure_ascii=False), encoding="utf-8"
            )
            self._case_cache_path.write_text(
                json.dumps(self._case_cache, indent=2, ensure_ascii=False), encoding="utf-8"
            )

    def inspect_media(self, media_rel_path: str) -> str:
        """Inspect a creative image (.jpg) or video (.mp4) once and cache the description."""
        if not media_rel_path:
            return ""
        with self._cache_lock:
            if media_rel_path in self._media_cache:
                return self._media_cache[media_rel_path]
        if self._daily_quota_exhausted:
            return ""

        full_path = self.dataset_dir / media_rel_path
        if not full_path.exists():
            return ""

        mime = "video/mp4" if full_path.suffix.lower() == ".mp4" else "image/jpeg"
        prompt = (
            "Describe this ad creative concisely for a performance marketer. "
            "Include: (1) main visual subjects, counts, and setting, "
            "(2) any on-screen text, offers, or CTA, and "
            "(3) for video, key scene transitions with approximate MM:SS timestamps. "
            "Keep under 80 words and state only what is directly visible/audible."
        )

        last_err: Exception | None = None
        for attempt in range(6):
            try:
                data = full_path.read_bytes()
                resp = self.client.models.generate_content(
                    model=self.model,
                    contents=[
                        types.Part.from_bytes(data=data, mime_type=mime),
                        prompt,
                    ],
                    config=types.GenerateContentConfig(temperature=0.1, max_output_tokens=300),
                )
                meta = resp.usage_metadata
                self.usage.record(
                    "media_inspection",
                    self.model,
                    getattr(meta, "prompt_token_count", 0) or 0,
                    getattr(meta, "candidates_token_count", 0) or 0,
                )
                text = (resp.text or "").strip()
                with self._cache_lock:
                    self._media_cache[media_rel_path] = text
                return text
            except Exception as exc:
                last_err = exc
                if "GenerateRequestsPerDay" in str(exc) or "PerDay" in str(exc):
                    self._daily_quota_exhausted = True
                    break
                time.sleep(min(60.0, 2.0 * (2**attempt)))
        return f"[Media inspection unavailable: {last_err}]"

    def synthesize_case(self, cache_key: str, prompt: str) -> dict[str, Any]:
        """Generate structured creative recommendations, proposed test, and rationale."""
        with self._cache_lock:
            if cache_key in self._case_cache:
                return self._case_cache[cache_key]
        if self._daily_quota_exhausted:
            raise RuntimeError("Gemini daily free-tier quota exhausted; using deterministic fallback.")

        last_err: Exception | None = None
        for attempt in range(6):
            try:
                resp = self.client.models.generate_content(
                    model=self.model,
                    contents=prompt,
                    config=types.GenerateContentConfig(
                        temperature=0.1,
                        response_mime_type="application/json",
                        max_output_tokens=2048,
                    ),
                )
                meta = resp.usage_metadata
                self.usage.record(
                    "case_synthesis",
                    self.model,
                    getattr(meta, "prompt_token_count", 0) or 0,
                    getattr(meta, "candidates_token_count", 0) or 0,
                )
                parsed = json.loads(resp.text or "{}")
                if not isinstance(parsed, dict):
                    raise ValueError("LLM response was not a JSON object")
                with self._cache_lock:
                    self._case_cache[cache_key] = parsed
                return parsed
            except Exception as exc:
                last_err = exc
                if "GenerateRequestsPerDay" in str(exc) or "PerDay" in str(exc):
                    self._daily_quota_exhausted = True
                    break
                time.sleep(min(60.0, 2.0 * (2**attempt)))
        raise RuntimeError(f"Gemini synthesis failed after retries: {last_err}")
