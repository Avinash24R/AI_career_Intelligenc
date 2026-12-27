import os
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit

from dotenv import load_dotenv


class ConfigError(RuntimeError):
    pass


def _int(name: str, default: int, low: int, high: int) -> int:
    raw = os.getenv(name, "").strip()
    try:
        value = int(raw) if raw else default
    except ValueError as exc:
        raise ConfigError(f"{name} must be a whole number") from exc
    return max(low, min(value, high))


@dataclass(frozen=True)
class Settings:
    gateway_url: str = "http://127.0.0.1:3421"
    gateway_key: str = field(default="", repr=False)  # repr=False: never printed
    model_fast: str = "auto"
    model_strong: str = "auto"
    llm_concurrency: int = 2
    llm_min_interval: float = 2.0
    run_token_budget: int = 150_000
    tokens_per_minute: int = 0
    serpapi_key: str = field(default="", repr=False)
    search_country: str = "in"
    max_searches: int = 60
    data_dir: Path = Path("var")
    cache_ttl_hours: int = 168

    @classmethod
    def from_env(cls) -> "Settings":
        load_dotenv()
        url = os.getenv("GATEWAY_URL", cls.gateway_url).strip().rstrip("/")
        parts = urlsplit(url)
        if parts.scheme not in ("http", "https") or not parts.hostname:
            raise ConfigError("GATEWAY_URL must be an http(s) URL")
        local = parts.hostname in ("127.0.0.1", "localhost", "::1")
        if parts.scheme == "http" and not local and os.getenv("ALLOW_INSECURE_GATEWAY", "").lower() != "true":
            raise ConfigError("Refusing to send the gateway key over plain http to a remote host")
        try:
            interval = float(os.getenv("LLM_MIN_INTERVAL_SECONDS", "2.0"))
        except ValueError as exc:
            raise ConfigError("LLM_MIN_INTERVAL_SECONDS must be a number") from exc
        return cls(
            gateway_url=url,
            gateway_key=os.getenv("GATEWAY_API_KEY", "").strip(),
            model_fast=os.getenv("LLM_MODEL_FAST", "auto").strip() or "auto",
            model_strong=os.getenv("LLM_MODEL_STRONG", "auto").strip() or "auto",
            llm_concurrency=_int("LLM_CONCURRENCY", 2, 1, 8),
            llm_min_interval=max(0.0, interval),
            run_token_budget=_int("RUN_TOKEN_BUDGET", 150_000, 1_000, 5_000_000),
            tokens_per_minute=_int("LLM_TOKENS_PER_MINUTE", 0, 0, 10_000_000),
            serpapi_key=(os.getenv("SEARCHAPI_API_KEY", "").strip()
                         or os.getenv("SERPAPI_API_KEY", "").strip()),
            search_country=os.getenv("SEARCH_COUNTRY", "in").strip()[:2] or "in",
            max_searches=_int("MAX_SEARCHES_PER_RUN", 60, 1, 500),
            data_dir=Path(os.getenv("DATA_DIR", "var")),
            cache_ttl_hours=_int("CACHE_TTL_HOURS", 168, 1, 24 * 90),
        )

    def require_keys(self) -> None:
        missing = [name for name, value in (
            ("GATEWAY_API_KEY", self.gateway_key),
            ("SEARCHAPI_API_KEY (or SERPAPI_API_KEY)", self.serpapi_key),
        ) if not value or value == "replace_me"]
        if missing:
            raise ConfigError(f"Set {', '.join(missing)} in .env")
