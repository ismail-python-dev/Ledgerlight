"""LLM client (OpenAI-compatible, e.g. OpenRouter) with record/replay, plus invoice extraction.

LLM_MODE:
  live    call the model
  record  serve a saved response when one exists, otherwise call the model and save it
          under fixtures/llm_replay/<sha256>.json
  replay  never call the network; serve saved responses (tests, CI, demos without a key)
"""
from __future__ import annotations

import hashlib
import json
import logging
import re
import sys
import time
import unicodedata
from collections.abc import Callable
from pathlib import Path

from pydantic import ValidationError

from ..config import Settings, get_settings
from .prompts import SYSTEM_PROMPT, USER_TEMPLATE
from .schema import FIELDS, TEXT_FIELDS, InvoiceFields

log = logging.getLogger(__name__)

MAX_CHARS, HEAD_CHARS, TAIL_CHARS = 60_000, 45_000, 15_000
ATTEMPTS = 3
MAX_TOKENS, REASONING_TOKENS = 12_000, 4_000  # answer budget = MAX_TOKENS - reasoning (a 70-line invoice fits)
BACKOFF_S = (2, 4)
DEFAULT_PRESENT_CONFIDENCE = 0.9

Transport = Callable[[list[dict]], str]


class LLMError(Exception):
    """The model could not produce a usable answer (after retries)."""


class _BadAnswer(Exception):
    pass


def _parse_json(content: str) -> dict:
    s = re.sub(r"^```(?:json)?\s*|\s*```$", "", content.strip(), flags=re.IGNORECASE)
    start, end = s.find("{"), s.rfind("}")
    if start < 0 or end <= start:
        raise _BadAnswer("no JSON object in response")
    try:
        obj = json.loads(s[start:end + 1])
    except json.JSONDecodeError as e:
        raise _BadAnswer(f"invalid JSON: {e}") from e
    if not isinstance(obj, dict):
        raise _BadAnswer("JSON is not an object")
    return obj


class LLMClient:
    def __init__(self, settings: Settings | None = None, transport: Transport | None = None,
                 mode: str | None = None, replay_dir: str | Path | None = None,
                 sleep: Callable[[float], None] = time.sleep):
        self.settings = settings or get_settings()
        self.mode = mode or self.settings.llm_mode
        self.replay_dir = Path(replay_dir or self.settings.llm_replay_dir)
        self._transport = transport
        self._sleep = sleep

    # --- transport -----------------------------------------------------------------------
    def _live(self, messages: list[dict]) -> str:
        if self._transport is not None:
            return self._transport(messages)
        from openai import OpenAI
        key = self.settings.openrouter_api_key
        if key is None:
            raise LLMError("OPENROUTER_API_KEY is not set (or use LLM_MODE=replay)")
        client = OpenAI(base_url=self.settings.llm_base_url, api_key=key.get_secret_value(),
                        timeout=self.settings.llm_timeout_s, max_retries=0)
        resp = client.chat.completions.create(
            model=self.settings.llm_model, messages=messages, temperature=0,
            response_format={"type": "json_object"}, max_tokens=MAX_TOKENS,
            # Reasoning models can otherwise spend the whole budget thinking and return no answer
            # (seen on an ambiguous invoice: 8000 reasoning tokens, empty content). OpenRouter caps it.
            extra_body={"reasoning": {"max_tokens": REASONING_TOKENS}})
        return resp.choices[0].message.content or ""

    @staticmethod
    def _retryable(e: Exception) -> bool:
        if isinstance(e, (TimeoutError, ConnectionError, _BadAnswer)):
            return True
        try:
            import openai
        except ImportError:  # pragma: no cover
            return False
        if isinstance(e, (openai.APITimeoutError, openai.APIConnectionError, openai.RateLimitError,
                          openai.InternalServerError)):
            return True
        return isinstance(e, openai.APIStatusError) and e.status_code >= 500

    def _key(self, system: str, user: str) -> str:
        return hashlib.sha256(f"{self.settings.llm_model}\n{system}\n{user}".encode()).hexdigest()

    # --- public --------------------------------------------------------------------------
    def complete_json(self, system: str, user: str) -> dict:
        key = self._key(system, user)
        path = self.replay_dir / f"{key}.json"
        if self.mode in ("replay", "record") and path.exists():  # record reuses answers it already has
            return _parse_json(json.loads(path.read_text(encoding="utf-8"))["response"])
        if self.mode == "replay":
            raise LLMError("no recording for this prompt (LLM_MODE=replay)")

        messages = [{"role": "system", "content": system}, {"role": "user", "content": user}]
        last: Exception | None = None
        for attempt in range(ATTEMPTS):
            try:
                content = self._live(messages)
                obj = _parse_json(content)
                if self.mode == "record":
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_text(json.dumps({"model": self.settings.llm_model, "response": content},
                                               ensure_ascii=False, indent=1), encoding="utf-8")
                return obj
            except Exception as e:  # noqa: BLE001 - classified below
                if isinstance(e, LLMError) or not self._retryable(e):
                    raise LLMError(f"LLM request failed: {type(e).__name__}: {e}"[:500]) from e
                last = e
                log.warning("llm attempt %d failed: %s", attempt + 1, e)
                if attempt < ATTEMPTS - 1:
                    self._sleep(self._retry_after(e) or BACKOFF_S[min(attempt, len(BACKOFF_S) - 1)])
        raise LLMError(f"LLM failed after {ATTEMPTS} attempts: {type(last).__name__}: {last}"[:500])

    @staticmethod
    def _retry_after(e: Exception) -> float | None:
        resp = getattr(e, "response", None)
        value = getattr(resp, "headers", {}).get("retry-after") if resp is not None else None
        try:
            return min(60.0, float(value)) if value else None
        except ValueError:
            return None


def _fold(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", unicodedata.normalize("NFKC", s).lower())


def ground(fields: InvoiceFields, source: str) -> InvoiceFields:
    """Drop text values that do not occur in the source document (hallucination guard) and
    fill in default confidences: present -> 0.9 unless the model said otherwise, null -> 0."""
    folded = _fold(source)
    conf = dict(fields.field_confidence)
    updates = {}
    for f in TEXT_FIELDS:
        v = getattr(fields, f)
        if v is not None and _fold(v) not in folded:
            updates[f] = None
    data = fields.model_copy(update=updates)
    for f in FIELDS:
        if getattr(data, f) is None:
            conf[f] = 0.0
        else:
            conf.setdefault(f, DEFAULT_PRESENT_CONFIDENCE)
    data.field_confidence = conf
    return data


def truncate(text: str) -> str:
    if len(text) <= MAX_CHARS:
        return text
    return text[:HEAD_CHARS] + "\n[... middle of document omitted ...]\n" + text[-TAIL_CHARS:]


def extract_invoice(text: str, client: LLMClient) -> InvoiceFields:
    raw = client.complete_json(SYSTEM_PROMPT, USER_TEMPLATE.format(text=truncate(text)))
    try:
        fields = InvoiceFields.model_validate(raw)
    except ValidationError as e:
        raise LLMError(f"LLM output does not match the invoice schema: {e.error_count()} errors") from e
    return ground(fields, text)


if __name__ == "__main__":  # manual smoke test: python -m app.extract.llm < invoice.txt
    logging.basicConfig(level=logging.INFO)
    result = extract_invoice(sys.stdin.read(), LLMClient())
    print(result.model_dump_json(indent=2))
