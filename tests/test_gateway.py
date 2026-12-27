import pytest
import requests

from app.config import ConfigError, Settings
from app.gateway import BudgetExhausted, GatewayError, extract_json
from app.schemas import Model
from tests.fakes import Response, completion


class Out(Model):
    value: int


def error(status, code, headers=None):
    return Response(status, {"error": {"code": code}}, headers)


def test_request_only_uses_fields_the_gateway_accepts(make_gateway):
    gateway, session, _ = make_gateway([completion('{"value": 1}')])
    assert gateway.ask(Out, "s", "u").value == 1
    call = session.calls[0]
    assert call["url"].endswith("/v1/chat/completions")
    assert set(call["body"]) == {"model", "messages", "temperature", "max_tokens"}
    assert call["body"]["max_tokens"] <= 2048
    assert call["headers"]["x-cache-mode"] == "exact_only"


def test_fenced_json_is_read(make_gateway):
    assert extract_json('Sure:\n```json\n{"value": 2}\n```') == {"value": 2}
    with pytest.raises(ValueError):
        extract_json("no json here")


def test_one_repair_then_give_up(make_gateway):
    gateway, session, _ = make_gateway([completion("nonsense"), completion("{}")])
    with pytest.raises(GatewayError):
        gateway.ask(Out, "s", "u")
    assert len(session.calls) == 2
    assert session.calls[1]["headers"]["x-cache-mode"] == "bypass"


def test_rate_limit_honours_retry_after(make_gateway):
    gateway, _, sleeps = make_gateway([error(429, "rate_limited", {"retry-after": "7"}),
                                       completion('{"value": 3}')])
    assert gateway.ask(Out, "s", "u").value == 3
    assert sleeps == [7.0]


@pytest.mark.parametrize("failure", [requests.Timeout(), requests.ConnectionError(),
                                     error(503, "overloaded"), error(504, "upstream_timeout")])
def test_transient_failures_are_bounded(make_gateway, failure):
    gateway, session, _ = make_gateway([failure] * 10)
    with pytest.raises(GatewayError):
        gateway.ask(Out, "s", "u")
    assert len(session.calls) == 4


def test_daily_budget_stops_without_retry(make_gateway):
    gateway, session, _ = make_gateway([error(429, "budget_exceeded", {"retry-after": "3600"})])
    with pytest.raises(BudgetExhausted):
        gateway.ask(Out, "s", "u")
    assert len(session.calls) == 1


def test_run_token_budget(make_gateway):
    gateway, _, _ = make_gateway([completion('{"value": 1}')], run_token_budget=100)
    gateway.ask(Out, "s", "a")
    with pytest.raises(BudgetExhausted):
        gateway.ask(Out, "s", "b")


def test_cached_unless_private(make_gateway):
    gateway, session, _ = make_gateway([completion('{"value": 1}')] * 3)
    gateway.ask(Out, "s", "u")
    gateway.ask(Out, "s", "u")
    assert len(session.calls) == 1
    gateway.ask(Out, "s", "p", private=True)
    gateway.ask(Out, "s", "p", private=True)
    assert len(session.calls) == 3


def test_oversized_prompt_is_refused_locally(make_gateway):
    gateway, session, _ = make_gateway()
    with pytest.raises(GatewayError):
        gateway.ask(Out, "s", "x" * 16_001)
    assert not session.calls


def test_remote_plain_http_refused(monkeypatch):
    monkeypatch.setenv("GATEWAY_URL", "http://gateway.example.com")
    monkeypatch.delenv("ALLOW_INSECURE_GATEWAY", raising=False)
    with pytest.raises(ConfigError):
        Settings.from_env()


def test_keys_never_in_repr():
    assert "topsecret" not in repr(Settings(gateway_key="topsecret", search_key="topsecret"))


def test_token_per_minute_pacing(make_gateway):
    gateway, _, sleeps = make_gateway([completion('{"value": 1}')] * 3, tokens_per_minute=5000)
    for prompt in ("a", "b", "c"):
        gateway.ask(Out, "s", prompt)  # each call reserves a bit over 2048 tokens
    assert len(sleeps) == 1 and 59 < sleeps[0] <= 60
