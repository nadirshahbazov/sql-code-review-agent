from __future__ import annotations

import asyncio
import json
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace

import httpx
import pytest
from pydantic import BaseModel, ConfigDict

from sql_review_agent.provider import Provider, ProviderError, Settings


class Decision(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    enabled: bool


LIVE = Settings(
    "openai_compatible", "https://provider.example/v1", "test-model", "private-test-value"
)
MESSAGES = [{"role": "user", "content": "Synthetic source"}]


def completion(content='{"enabled":true}', **extra):
    return httpx.Response(200, json={"choices": [{"message": {"content": content}}], **extra})


def provider(handler, **kwargs):
    return Provider(
        LIVE, max_calls=kwargs.pop("max_calls", 3), transport=httpx.MockTransport(handler), **kwargs
    )


def test_adapter_posts_real_compatible_request_and_returns_validated_output():
    def handler(request):
        assert request.method == "POST"
        assert request.url == "https://provider.example/v1/chat/completions"
        assert request.headers["authorization"] == "Bearer private-test-value"
        payload = json.loads(request.content)
        assert payload["model"] == "test-model"
        assert payload["max_tokens"] == 4096
        assert payload["stream"] is False
        assert "JSON Schema:" in payload["messages"][0]["content"]
        assert payload["messages"][1:] == MESSAGES
        return completion(usage={"prompt_tokens": 42, "completion_tokens": 9, "total_tokens": 51})

    adapter = provider(handler)
    checked = []
    assert adapter.complete(MESSAGES, Decision, validate=checked.append) == Decision(enabled=True)
    assert checked == [Decision(enabled=True)]
    assert adapter.calls == 1
    assert adapter.remaining_calls == 2
    assert adapter.usage == {"prompt_tokens": 42, "completion_tokens": 9, "total_tokens": 51}


def test_demo_default_is_offline(monkeypatch):
    for key in ("LLM_PROVIDER", "LLM_BASE_URL", "LLM_MODEL", "LLM_API_KEY"):
        monkeypatch.delenv(key, raising=False)
    settings = Settings.from_env()
    assert settings.provider == "demo"
    assert not settings.live_available

    def no_network(_request):
        pytest.fail("Offline configuration made a network request")

    adapter = Provider(settings, max_calls=3, transport=httpx.MockTransport(no_network))
    with pytest.raises(ProviderError, match="explicit LLM_MODEL") as caught:
        adapter.complete(MESSAGES, Decision)
    assert caught.value.code == "PROVIDER_NOT_CONFIGURED"
    assert adapter.calls == 0


@pytest.mark.parametrize(
    "base_url",
    [
        "http://provider.example/v1",
        "http://localhost.provider.example/v1",
        "https://user:pass@provider.example/v1",
        "https://provider.example/v1?secret=ignored",
        "https://provider.example/v1?",
        "https://provider.example/v1#",
        "https://☃.example/v1",
        "https://provider.example:bad/v1",
        "https://provider.example\\redirect",
    ],
)
def test_untrusted_endpoint_configuration_is_rejected(base_url):
    settings = replace(LIVE, base_url=base_url)
    assert not settings.live_available

    def no_network(_request):
        pytest.fail("Invalid configuration should be rejected before any provider request")

    adapter = Provider(settings, max_calls=1, transport=httpx.MockTransport(no_network))
    with pytest.raises(ProviderError) as caught:
        adapter.complete(MESSAGES, Decision)
    assert caught.value.code == "PROVIDER_NOT_CONFIGURED"
    assert base_url not in str(caught.value)
    assert LIVE.api_key not in str(caught.value)
    assert adapter.calls == 0


def test_endpoint_preserves_an_encoded_path_prefix_and_appends_the_route_once():
    settings = replace(LIVE, base_url="https://provider.example/gateway%2Fregion/v1/")

    def handler(request):
        assert request.url.raw_path == b"/gateway%2Fregion/v1/chat/completions"
        return completion()

    adapter = Provider(settings, max_calls=1, transport=httpx.MockTransport(handler))
    assert adapter.complete(MESSAGES, Decision).enabled


@pytest.mark.parametrize("host", ["localhost", "127.0.0.1", "[::1]"])
def test_trusted_loopback_http_endpoint_can_run_without_key(host):
    settings = replace(LIVE, base_url=f"http://{host}:7999/v1", api_key="")
    assert settings.live_available

    def handler(request):
        assert request.url == f"http://{host}:7999/v1/chat/completions"
        assert "authorization" not in request.headers
        return completion()

    adapter = Provider(settings, max_calls=1, transport=httpx.MockTransport(handler))
    assert adapter.complete(MESSAGES, Decision).enabled


def test_remote_configuration_requires_key_and_excludes_it_from_repr():
    assert not replace(LIVE, api_key="").live_available
    assert LIVE.api_key not in repr(LIVE)


@pytest.mark.parametrize(
    ("status", "code", "error_status", "calls"),
    [
        (401, "PROVIDER_AUTH", 502, 1),
        (403, "PROVIDER_AUTH", 502, 1),
        (429, "PROVIDER_RATE_LIMIT", 502, 2),
        (503, "PROVIDER_UNAVAILABLE", 502, 2),
        (504, "PROVIDER_TIMEOUT", 504, 2),
        (307, "PROVIDER_REJECTED", 502, 1),
    ],
)
def test_provider_error_redacts_upstream_body_and_bounds_retries(status, code, error_status, calls):
    def handler(_request):
        return httpx.Response(
            status, text=LIVE.api_key, headers={"location": "https://elsewhere.example"}
        )

    adapter = provider(handler)
    with pytest.raises(ProviderError) as caught:
        adapter.complete(MESSAGES, Decision)
    assert caught.value.code == code
    assert caught.value.status_code == error_status
    assert LIVE.api_key not in str(caught.value)
    assert adapter.calls == calls


def test_timeout_never_exceeds_shared_budget():
    async def handler(_request):
        await asyncio.sleep(10)
        return completion()

    adapter = provider(handler, timeout_seconds=0.01, deadline_seconds=0.05, max_calls=1)
    with pytest.raises(ProviderError) as caught:
        adapter.complete(MESSAGES, Decision)
    assert caught.value.code == "PROVIDER_TIMEOUT"
    assert caught.value.status_code == 504
    assert adapter.calls == 1
    assert adapter.remaining_calls == 0


@pytest.mark.parametrize(
    "make_response",
    [
        lambda: httpx.Response(200, text="not json"),
        lambda: httpx.Response(200, json={"unexpected": "field"}),
        lambda: completion("{bad syntax}"),
        lambda: completion('{"enabled":"yes"}'),
        lambda: completion('{"enabled":true,"surprise":"untrusted"}'),
        lambda: completion(None),
        lambda: httpx.Response(
            200,
            json={
                "choices": [{"finish_reason": "length", "message": {"content": '{"enabled":true}'}}]
            },
        ),
    ],
)
def test_invalid_provider_output_requires_product_owned_repair(make_response):
    adapter = provider(lambda _request: make_response())
    with pytest.raises(ProviderError) as caught:
        adapter.complete(MESSAGES, Decision)
    assert caught.value.code == "INVALID_PROVIDER_OUTPUT"
    assert adapter.calls == 1
    assert not caught.value.retryable


def test_transport_retry_leaves_only_remaining_calls_for_repair():
    sequence = iter([httpx.Response(429), completion('{"enabled":"no"}'), completion()])
    adapter = provider(lambda _request: next(sequence))
    with pytest.raises(ProviderError) as caught:
        adapter.complete(MESSAGES, Decision)
    assert caught.value.code == "INVALID_PROVIDER_OUTPUT"
    assert adapter.remaining_calls == 1
    assert adapter.complete(MESSAGES, Decision).enabled
    with pytest.raises(ProviderError) as budget_error:
        adapter.complete(MESSAGES, Decision)
    assert budget_error.value.code == "PROVIDER_BUDGET_EXHAUSTED"
    assert adapter.calls == 3


def test_request_size_and_response_size_are_bounded():
    def handler(_request):
        return completion("x" * 1024)

    tiny_in = provider(handler, max_input_bytes=10)
    with pytest.raises(ProviderError, match="provider input limit"):
        tiny_in.complete(MESSAGES, Decision)
    assert tiny_in.calls == 0

    tiny_out = provider(handler, max_output_bytes=100)
    with pytest.raises(ProviderError, match="output limit"):
        tiny_out.complete(MESSAGES, Decision)


def test_sync_completion_also_works_in_a_host_with_an_event_loop():
    adapter = provider(lambda _request: completion())

    async def running_host():
        return adapter.complete(MESSAGES, Decision)

    with ThreadPoolExecutor(max_workers=1) as executor:
        assert executor.submit(lambda: asyncio.run(running_host())).result().enabled
