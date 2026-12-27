"""The only path to a model: AI Gateway's POST /v1/chat/completions.

Matches the gateway's contract: unknown fields are rejected (so no
response_format), one message is at most 16000 characters, max_tokens at most
2048, and 429/503 carry Retry-After."""
import json
import random
import threading
import time
from collections import deque
from typing import TypeVar

import requests
from pydantic import BaseModel, ValidationError

from app.config import Settings
from app.obs import event
from app.security import SYSTEM_GUARD
from app.store import Store

MAX_MESSAGE_CHARS = 16_000
MAX_OUTPUT_TOKENS = 2048
MAX_ATTEMPTS = 4

T = TypeVar("T", bound=BaseModel)
ModelT = TypeVar("ModelT", bound=BaseModel)


class GatewayError(RuntimeError):
    pass


class BudgetExhausted(GatewayError):
    """Stops the whole run; finished work is checkpointed."""


def extract_json(text: str) -> dict:
    """First complete JSON object in a reply that may carry fences or prose."""
    decoder = json.JSONDecoder()
    start = text.find("{")
    while start != -1:
        try:
            value, _ = decoder.raw_decode(text[start:])
            if isinstance(value, dict):
                return value
        except ValueError:
            pass
        start = text.find("{", start + 1)
    raise ValueError("no JSON object in model reply")


class Gateway:
    def __init__(self, settings: Settings, store: Store, session=None, sleep=time.sleep, run_id: str = "-"):
        self.settings, self.store, self.sleep, self.run_id = settings, store, sleep, run_id
        self.session = session or requests.Session()
        self.usage = {"calls": 0, "local_cache_hits": 0, "gateway_cache_hits": 0, "prompt_tokens": 0,
                      "completion_tokens": 0, "cost_usd": 0.0, "saved_usd": 0.0}
        self._lock = threading.Lock()
        self._slots = threading.BoundedSemaphore(settings.llm_concurrency)
        self._next_start = 0.0
        self._window: deque = deque()  # (start time, estimated tokens)

    def ask(self, schema: type[ModelT], system: str, user: str, *, tier: str = "fast",
            private: bool = False, max_tokens: int = MAX_OUTPUT_TOKENS) -> ModelT:
        """Returns a validated `schema` instance. `private=True` (resume,
        outreach) is never cached here or in the gateway."""
        model = self.settings.model_strong if tier == "strong" else self.settings.model_fast
        fields = json.dumps(schema.model_json_schema(), separators=(",", ":"))
        system = f"{system}\n{SYSTEM_GUARD}\nThe JSON object must match this JSON Schema:\n{fields}"
        if len(system) > MAX_MESSAGE_CHARS or len(user) > MAX_MESSAGE_CHARS:
            raise GatewayError(f"prompt exceeds {MAX_MESSAGE_CHARS} characters for {schema.__name__}")
        key = self.store.key("llm", model, system, user)
        if not private and (hit := self.store.get(key)) is not None:
            self._count(local_cache_hits=1)
            return schema.model_validate(hit)

        messages = [{"role": "system", "content": system}, {"role": "user", "content": user}]
        problem = ""
        for attempt in range(2):  # one repair attempt, never more
            text = self._post(model, messages, max_tokens, bypass=private or attempt > 0)
            try:
                result = schema.model_validate(extract_json(text))
            except (ValueError, ValidationError) as exc:
                problem = type(exc).__name__
                event("llm_invalid_output", schema=schema.__name__, attempt=attempt + 1)
                messages = [{"role": "system", "content": system},
                            {"role": "user", "content": user},
                            {"role": "user", "content": "Your last reply was not valid. Reply again with a "
                                                        "shorter, complete JSON object that matches the schema."}]
                continue
            if not private:
                self.store.put(key, result.model_dump(mode="json"))
            return result
        raise GatewayError(f"model did not return valid {schema.__name__} ({problem})")

    def _count(self, **values) -> None:
        with self._lock:
            for name, value in values.items():
                self.usage[name] += value

    def _pace(self, tokens: int) -> None:
        """Spaces requests and keeps estimated tokens under LLM_TOKENS_PER_MINUTE."""
        limit = self.settings.tokens_per_minute
        with self._lock:
            now = time.monotonic()
            start = max(now, self._next_start)
            if limit:
                while True:
                    live = [(t, n) for t, n in self._window if t + 60 > start]
                    if not live or sum(n for _, n in live) + tokens <= limit:
                        break
                    start = live[0][0] + 60
                self._window = deque(live)
                self._window.append((start, tokens))
            self._next_start = start + self.settings.llm_min_interval
        if start > now:
            self.sleep(start - now)

    def _post(self, model: str, messages: list, max_tokens: int, bypass: bool) -> str:
        used = self.usage["prompt_tokens"] + self.usage["completion_tokens"]
        if used >= self.settings.run_token_budget:
            raise BudgetExhausted("RUN_TOKEN_BUDGET reached")
        headers = {"Authorization": f"Bearer {self.settings.gateway_key}",
                   # Honoured with CACHE_POLICY=tirac: never fuzzy-match one company's answer to another's.
                   "x-cache-mode": "bypass" if bypass else "exact_only"}
        body = {"model": model, "messages": messages, "temperature": 0.2,
                "max_tokens": min(max_tokens, MAX_OUTPUT_TOKENS)}
        reason = "unknown"
        for attempt in range(MAX_ATTEMPTS):
            self._pace(sum(len(m["content"]) for m in messages) // 4 + body["max_tokens"])
            retry_after = None
            try:
                with self._slots:
                    response = self.session.post(f"{self.settings.gateway_url}/v1/chat/completions",
                                                 json=body, headers=headers, timeout=(5, 135),
                                                 allow_redirects=False)
            except requests.ConnectionError:
                reason = "cannot connect to the gateway"
            except requests.Timeout:
                reason = "gateway timeout"
            else:
                if response.status_code == 200:
                    return self._read(response)
                code = self._error_code(response)
                reason = f"HTTP {response.status_code} {code}"
                if code == "budget_exceeded":
                    raise BudgetExhausted("the gateway's daily token budget for this key is used up")
                if response.status_code == 401:
                    raise GatewayError("gateway rejected GATEWAY_API_KEY")
                if code == "model_unavailable":
                    raise GatewayError(f"gateway cannot serve model '{model}': check LLM_MODEL_FAST/STRONG")
                if response.status_code not in (429, 502, 503, 504):
                    break
                retry_after = response.headers.get("retry-after")
            if attempt < MAX_ATTEMPTS - 1:
                try:
                    delay = (min(float(retry_after), 60.0) if isinstance(retry_after, (str, int, float))
                             else 2 ** attempt + random.random())  # nosec B311
                except (TypeError, ValueError):
                    delay = 2 ** attempt + random.random()  # nosec B311 - jitter only
                event("gateway_retry", reason=reason, attempt=attempt + 1, delay=round(delay, 1))
                self.sleep(delay)
        raise GatewayError(f"gateway request failed: {reason}")

    @staticmethod
    def _error_code(response) -> str:
        try:
            return str(response.json()["error"]["code"])[:60]
        except (ValueError, KeyError, TypeError):
            return ""

    def _read(self, response) -> str:
        try:
            data = response.json()
            choice = data["choices"][0]
            text = choice["message"]["content"] or ""
            usage = data.get("usage", {})
        except (ValueError, KeyError, IndexError, TypeError) as exc:
            raise GatewayError("gateway returned an unexpected response shape") from exc
        head = response.headers
        cached = head.get("x-gateway-cache", "miss")
        hit = cached != "miss"
        self._count(calls=1,
                    gateway_cache_hits=int(hit),
                    prompt_tokens=0 if hit else int(usage.get("prompt_tokens", 0)),
                    completion_tokens=0 if hit else int(usage.get("completion_tokens", 0)),
                    cost_usd=float(head.get("x-gateway-cost-usd", 0) or 0),
                    saved_usd=float(head.get("x-gateway-saved-usd", 0) or 0))
        row = {"model": head.get("x-gateway-model", ""), "cache": cached,
               "request_id": head.get("x-request-id", ""), "finish": choice.get("finish_reason", "")}
        self.store.audit(self.run_id, "llm_call", row)
        event("llm_call", **row)
        return text
