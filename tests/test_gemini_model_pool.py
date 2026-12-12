import json
from datetime import datetime
from functools import partial
from types import SimpleNamespace
from unittest.mock import Mock

import httpx
import pytest
from google.genai import errors, types
from pydantic import BaseModel

from backend import chat_engine as chat
from backend.config.config import Settings
from backend.llm import gemini_pool, providers
from backend.llm.gemini_pool import configured_gemini_quota
from backend.llm.gemini_quota import GeminiLimits, GeminiQuota, GeminiQuotaUnavailable

FIRST = "gemini-3.8-flash"
SECOND = "gemini-3.5-flash-lite"


@pytest.fixture
def clock():
    return Mock(return_value=datetime.fromisoformat("2026-12-12T18:00:00+00:00").timestamp())


@pytest.fixture
def quota(clock):
    return GeminiQuota(
        {FIRST: GeminiLimits(rpm=5, tpm=250000, rpd=10), SECOND: GeminiLimits(rpm=5, tpm=250000, rpd=10)}, clock=clock
    )


class Answer(BaseModel):
    answer: str


def response(*parts):
    return types.GenerateContentResponse(
        candidates=[types.Candidate(content=types.Content(role="model", parts=list(parts)))],
        usage_metadata=types.GenerateContentResponseUsageMetadata(prompt_token_count=12, total_token_count=24),
    )


def create_providers(monkeypatch, quota, *scripts):
    clients = [SimpleNamespace(models=SimpleNamespace(generate_content=Mock(side_effect=script))) for script in scripts]
    constructor = Mock(side_effect=clients)
    monkeypatch.setattr(providers.genai, "Client", constructor)
    chain = [providers.GeminiProvider(api_key="fake-sdk-key", model=model, quota=quota) for model in quota.limits]
    return chain, [client.models.generate_content for client in clients], constructor


def signed_call(name, signature):
    return response(
        types.Part(
            function_call=types.FunctionCall(id=name, name=name, args={}),
            thought_signature=signature,
        )
    )


def chat_kwargs():
    return {
        "user_id": "pool-user",
        "user_email": "pool@example.test",
        "granted_scopes": [],
        "conversation_history": [{"role": "user", "content": "Check my Workspace items."}],
    }


def rate_error(*, daily=False, code=429, delay="31.5s"):
    details = [{"@type": "type.googleapis.com/google.rpc.RetryInfo", "retryDelay": delay}]
    if daily:
        details.append(
            {
                "@type": "type.googleapis.com/google.rpc.QuotaFailure",
                "violations": [
                    {"quotaId": "GenerateRequestsPerDayPerProjectPerModel-FreeTier"},
                ],
            }
        )
    return errors.APIError(code, {"error": {"status": "RESOURCE_EXHAUSTED", "details": details}})


def test_empty_quota_override_enables_the_default_pool(monkeypatch):
    for key in ("GEMINI_MODELS", "GEMINI_MODEL", "GEMINI_MODEL_LIMITS"):
        monkeypatch.setenv(key, "")
    settings = Settings(
        _env_file=None, gemini_api_key="fake-sdk-key", vertex_api_key="", openrouter_api_key="", groq_api_key=""
    )
    expected = [
        ("gemini-4-hydrogen", 5, 250_000, 20),
        ("gemini-3.8-flash", 5, 250_000, 20),
        ("gemini-3.6-flash", 5, 250_000, 20),
        ("gemini-3-flash-preview", 5, 250_000, 20),
        ("gemini-3.5-flash-lite", 15, 250_000, 500),
        ("gemini-3.1-flash-lite", 15, 250_000, 500),
        ("gemini-2.5-flash-lite", 10, 250_000, 20),
    ]
    quota = configured_gemini_quota(settings)
    assert [(model, limits.rpm, limits.tpm, limits.rpd) for model, limits in quota.limits.items()] == expected

    sdk = Mock()
    generate = sdk.return_value.models.generate_content
    generate.return_value = response(types.Part(text="Gemini served the call."))
    monkeypatch.setattr(providers.genai, "Client", sdk)
    monkeypatch.setattr(providers, "get_settings", lambda: settings)
    providers.get_llm_provider.cache_clear()
    try:
        provider = providers.get_llm_provider()
        result = provider.generate_content(contents=[], system_instruction="Answer", function_declarations=[])
    finally:
        providers.get_llm_provider.cache_clear()

    assert result.text == "Gemini served the call."
    generate.assert_called_once()
    assert generate.call_args.kwargs["model"] == expected[0][0]


@pytest.mark.parametrize(
    ("alias", "target"),
    [("gemini-3.7-flash", "gemini-3.8-flash"), ("gemini-3.5-flash", "gemini-3.6-flash")],
)
def test_redirect_alias_and_target_share_the_same_quota(alias, target, monkeypatch, clock):
    monkeypatch.setattr(gemini_pool, "GeminiQuota", partial(GeminiQuota, clock=clock))
    settings = Settings(_env_file=None, gemini_models="", gemini_model=alias, gemini_model_limits="")
    alias_quota = configured_gemini_quota(settings)
    [alias_model] = alias_quota.limits
    alias_quota.reserve(alias_model, 10)

    settings.gemini_models = f"{target},models/{alias}"
    target_quota = configured_gemini_quota(settings)
    assert list(target_quota.limits) == [target]
    for _ in range(4):
        target_quota.reserve(target, 10)

    for quota in (alias_quota, target_quota):
        assert quota.snapshot()["models"][0]["used"] == {"rpm": 5, "tpm": 50, "rpd": 5}
        with pytest.raises(GeminiQuotaUnavailable):
            quota.reserve(target, 1)


def test_config_uses_explicit_order_and_does_not_double_count_redirected_aliases():
    settings = Settings(
        gemini_model="gemini-3.1-pro-preview",
        gemini_models=f" {SECOND}, models/gemini-3.7-flash, {FIRST}, {SECOND}, gemini-3.1-pro-preview",
        gemini_model_limits=json.dumps(
            {
                FIRST: {"rpm": 5, "tpm": 10000, "rpd": 10},
                SECOND: {"rpm": 15, "tpm": 10000, "rpd": 500},
            }
        ),
    )
    assert list(configured_gemini_quota(settings).limits) == [SECOND, FIRST]
    assert configured_gemini_quota(settings).limits[FIRST] == GeminiLimits(rpm=5, tpm=10_000, rpd=10)

    settings.gemini_models = ""
    settings.gemini_model = "gemini-3.7-flash"
    assert list(configured_gemini_quota(settings).limits) == [FIRST]


def test_preflight_estimates_system_schema_and_prompt_before_sdk_call(monkeypatch, clock):
    quota = GeminiQuota({FIRST: GeminiLimits(rpm=2, tpm=900, rpd=2)}, clock=clock)
    [provider], [generate], _ = create_providers(monkeypatch, quota, [response(types.Part(text='{"answer":"yes"}'))])
    contents = [types.Content(role="user", parts=[types.Part(text="short")])]
    with pytest.raises(GeminiQuotaUnavailable):
        provider.generate_structured(schema=Answer, contents=contents, system_instruction="한" * 400)
    generate.assert_not_called()

    assert provider.generate_structured(schema=Answer, contents=contents, system_instruction="One word") == Answer(
        answer="yes"
    )
    assert quota.snapshot()["models"][0]["used"] == {"rpm": 1, "tpm": 12, "rpd": 1}


def test_structured_repair_reserves_again_and_falls_through_on_rpm(monkeypatch, clock):
    quota = GeminiQuota(
        {FIRST: GeminiLimits(rpm=1, tpm=250000, rpd=10), SECOND: GeminiLimits(rpm=5, tpm=250000, rpd=10)}, clock=clock
    )
    chain, (first, second), constructor = create_providers(
        monkeypatch, quota, [response(types.Part(text="invalid JSON"))], [response(types.Part(text='{"answer":"yes"}'))]
    )

    decision = providers.ProviderChain(chain).generate_structured(
        schema=Answer, contents=[], system_instruction="Answer"
    )

    assert decision == Answer(answer="yes")
    assert first.call_count == second.call_count == 1
    assert all(call.kwargs["http_options"].retry_options.attempts == 1 for call in constructor.call_args_list)
    assert all(call.kwargs["vertexai"] is False for call in constructor.call_args_list)


@pytest.mark.parametrize("daily", [False, True])
def test_google_limited_model_moves_down_and_is_not_retried_early(monkeypatch, quota, clock, daily):
    chain, (first, second), _ = create_providers(
        monkeypatch,
        quota,
        [rate_error(daily=daily, code=429 if daily else 503), response(types.Part(text="recovered"))],
        [response(types.Part(text="next"))] * 3,
    )
    invoke = providers.ProviderChain(chain).generate_content
    args = {"contents": [], "system_instruction": "Answer", "function_declarations": []}

    assert invoke(**args).text == "next"
    clock.return_value += 31.49
    assert invoke(**args).text == "next"
    first.assert_called_once()
    clock.return_value += 0.01
    if daily:
        assert invoke(**args).text == "next"
        assert quota.snapshot()["models"][0]["remaining"]["rpd"] == 0
        first.assert_called_once()
    else:
        assert invoke(**args).text == "recovered"
        assert first.call_count == 2
    assert second.call_count >= 2


def test_exhausted_pool_uses_openrouter_then_groq(monkeypatch, quota):
    chain, calls, _ = create_providers(monkeypatch, quota, [], [])
    for model in quota.limits:
        quota.apply_rate_limit(model, {"message": "Project quota exceeded per day"})

    hosts = []

    def send(request):
        hosts.append(request.url.host)
        if request.url.host == "openrouter.ai":
            return httpx.Response(503)
        return httpx.Response(200, json={"choices": [{"message": {"content": "Groq answered"}}]})

    with httpx.Client(transport=httpx.MockTransport(send)) as http:
        monkeypatch.setattr(providers.httpx, "post", http.post)
        chain.extend(
            [
                providers.OpenAICompatibleProvider(
                    name="OpenRouter", api_key="fake", model="fake", base_url="https://openrouter.ai/api/v1"
                ),
                providers.OpenAICompatibleProvider(
                    name="Groq", api_key="fake", model="fake", base_url="https://api.groq.com/openai/v1"
                ),
            ]
        )
        result = providers.ProviderChain(chain).generate_content(
            contents=[], system_instruction="Answer", function_declarations=[]
        )

    assert result.text == "Groq answered"
    assert hosts == ["openrouter.ai", "api.groq.com"]
    for generate in calls:
        generate.assert_not_called()


def test_chat_pin_uses_same_model_and_echoes_native_signature(monkeypatch, quota):
    chain, (first, second), _ = create_providers(
        monkeypatch,
        quota,
        [signed_call("first_lookup", b"first-signature"), response(types.Part(text="Found it."))],
        [],
    )
    monkeypatch.setattr(chat, "get_llm_provider", lambda: providers.ProviderChain(chain))
    dispatch = Mock(return_value=chat.ToolExecution("lookup", [], {"found": True}, 0, 1))
    monkeypatch.setattr(chat, "_dispatch_tool", dispatch)

    result = chat._handle_llm_turn(**chat_kwargs())

    assert result.assistant_content == "Found it."
    dispatch.assert_called_once()
    sent = first.call_args.kwargs["contents"]
    assert sent[-2].parts[0].thought_signature == b"first-signature"
    assert sent[-1].parts[0].function_response.id == "first_lookup"
    second.assert_not_called()


def test_midturn_switch_keeps_tool_results_but_only_new_models_native_signatures(monkeypatch, quota):
    chain, (first, second), _ = create_providers(
        monkeypatch,
        quota,
        [signed_call("first_lookup", b"first-signature"), rate_error()],
        [signed_call("second_lookup", b"second-signature"), response(types.Part(text="I found both items."))],
    )
    shared_chain = providers.ProviderChain(chain)
    monkeypatch.setattr(chat, "get_llm_provider", lambda: shared_chain)
    dispatch = Mock(
        side_effect=[
            chat.ToolExecution("first", [], {"data": "first receipt"}, 0, 1),
            chat.ToolExecution("second", [], {"data": "second receipt"}, 0, 1),
        ]
    )
    monkeypatch.setattr(chat, "_dispatch_tool", dispatch)

    result = chat._handle_llm_turn(**chat_kwargs())

    assert result.assistant_content == "I found both items."
    assert [call.args[0].name for call in dispatch.call_args_list] == ["first_lookup", "second_lookup"]
    assert first.call_count == second.call_count == 2
    first_handoff = second.call_args_list[0].kwargs["contents"]
    # The app appends future turns to the original list, never to another
    # model's portable version of the history.
    portable = [part for content in first_handoff for part in content.parts]
    assert not any(part.thought_signature or part.function_call or part.function_response for part in portable)
    assert any("first receipt" in (part.text or "") for part in portable)
    assert "do not repeat completed actions" in second.call_args.kwargs["config"].system_instruction
    final_contents = second.call_args.kwargs["contents"]
    assert final_contents[-2].parts[0].thought_signature == b"second-signature"
    assert final_contents[-1].parts[0].function_response.name == "second_lookup"
    assert all(part.thought_signature != b"first-signature" for content in final_contents for part in content.parts)


def test_turn_does_not_jump_back_when_a_preferred_model_recovers(monkeypatch, quota, clock):
    quota.apply_rate_limit(
        FIRST,
        {
            "details": [
                {"@type": "type.googleapis.com/google.rpc.RetryInfo", "retryDelay": "1s"},
            ]
        },
    )
    chain, (first, second), _ = create_providers(monkeypatch, quota, [], [])
    shared_chain = providers.ProviderChain(chain)
    monkeypatch.setattr(chat, "get_llm_provider", lambda: shared_chain)
    monkeypatch.setattr(chat, "_dispatch_tool", Mock(return_value=chat.ToolExecution("lookup", [], {"ok": True}, 0, 1)))

    def generate(**kwargs):
        if len(kwargs["contents"]) == 1:
            clock.return_value += 2
            return signed_call("lookup", b"keep-this-signature")
        assert kwargs["contents"][-2].parts[0].thought_signature == b"keep-this-signature"
        return response(types.Part(text="Pinned model completed the turn."))

    second.side_effect = generate
    result = chat._handle_llm_turn(**chat_kwargs())

    assert result.assistant_content == "Pinned model completed the turn."
    assert second.call_count == 2
    first.assert_not_called()


@pytest.mark.parametrize(
    ("code", "status"),
    [
        (400, "INVALID_ARGUMENT"),
        (400, "FAILED_PRECONDITION"),
        (401, "UNAUTHENTICATED"),
        (413, "PAYLOAD_TOO_LARGE"),
        (422, "UNPROCESSABLE_ENTITY"),
    ],
)
@pytest.mark.parametrize("structured", [False, True])
def test_request_rejection_skips_pool_for_one_call(monkeypatch, quota, code, status, structured):
    rejection = errors.ClientError(code, {"error": {"status": status}})
    chain, (first, second), _ = create_providers(
        monkeypatch, quota, [rejection, response(types.Part(text='{"answer":"ok"}'))], []
    )
    fallback = Mock()
    fallback.openrouter.generate_content.side_effect = RuntimeError("unavailable")
    fallback.openrouter.generate_structured.side_effect = RuntimeError("unavailable")
    providers_chain = providers.ProviderChain([*chain, fallback.openrouter, fallback.groq])
    if structured:
        invoke = partial(providers_chain.generate_structured, schema=Answer, contents=[], system_instruction="Answer")
        method = "generate_structured"
    else:
        invoke = partial(
            providers_chain.generate_content, contents=[], system_instruction="Answer",
            function_declarations=chat._function_declarations(),
        )
        method = "generate_content"

    assert invoke() is getattr(fallback.groq, method).return_value
    assert [call[0] for call in fallback.mock_calls] == [f"openrouter.{method}", f"groq.{method}"]
    first.assert_called_once()
    second.assert_not_called()
    invoke()
    assert first.call_count == 2
    second.assert_not_called()
    assert len(fallback.mock_calls) == 2


def test_gemini_server_error_still_tries_next_model(monkeypatch, quota):
    chain, (first, second), _ = create_providers(
        monkeypatch, quota, [errors.ServerError(503, {"error": {"status": "UNAVAILABLE"}})],
        [response(types.Part(text="next"))],
    )
    result = providers.ProviderChain(chain).generate_content(
        contents=[], system_instruction="Answer", function_declarations=[]
    )
    assert result.text == "next"
    first.assert_called_once()
    second.assert_called_once()


@pytest.mark.parametrize(("code", "status"), [(403, "PERMISSION_DENIED"), (404, "NOT_FOUND")])
@pytest.mark.parametrize("structured", [False, True])
def test_model_rejection_warns_and_rotates(monkeypatch, quota, caplog, code, status, structured):
    rejection = errors.ClientError(code, {"error": {"status": status}})
    chain, (first, second), _ = create_providers(
        monkeypatch, quota, [rejection], [response(types.Part(text='{"answer":"next"}'))]
    )
    openrouter = Mock()
    pool = providers.ProviderChain([*chain, openrouter])
    if structured:
        result = pool.generate_structured(schema=Answer, contents=[], system_instruction="Answer")
        assert result == Answer(answer="next")
    else:
        result = pool.generate_content(contents=[], system_instruction="Answer", function_declarations=[])
        assert result.text == '{"answer":"next"}'

    first.assert_called_once()
    second.assert_called_once()
    assert not openrouter.mock_calls
    assert any(
        record.levelname == "WARNING" and "provider=Gemini error=ClientError" in record.getMessage()
        for record in caplog.records
    )
