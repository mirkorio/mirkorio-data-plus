import asyncio

import pytest

from app import gemini


def _mock_error_response(monkeypatch, status_code: int) -> None:
    class MockResponse:
        def __init__(self) -> None:
            self.status_code = status_code

    class MockAsyncClient:
        def __init__(self, timeout) -> None:
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb) -> None:
            pass

        async def post(self, url, headers, json) -> MockResponse:
            return MockResponse()

    monkeypatch.setattr(gemini.httpx, "AsyncClient", MockAsyncClient)


@pytest.mark.parametrize(
    ("upstream_status", "model", "expected_status", "message"),
    [
        (404, "gemini-missing-model", 502, "does not support generateContent"),
        (503, "gemini-3.8-flash", 503, "temporarily unavailable"),
        (403, "gemini-3.8-flash", 503, "Gemini rejected the API key or its access"),
    ],
)
def test_upstream_http_errors_are_actionable_and_redacted(
    monkeypatch,
    caplog: pytest.LogCaptureFixture,
    upstream_status: int,
    model: str,
    expected_status: int,
    message: str,
) -> None:
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    monkeypatch.setenv("GEMINI_MODEL", model)
    _mock_error_response(monkeypatch, upstream_status)

    with pytest.raises(gemini.GeminiServiceError) as caught:
        asyncio.run(gemini._generate("private prompt"))

    assert caught.value.status_code == expected_status
    assert message in str(caught.value)
    assert model in caplog.text
    assert "test-key" not in caplog.text
    assert "private prompt" not in caplog.text


def _mock_success_response(monkeypatch, response_text: str) -> list[dict]:
    requests: list[dict] = []

    class MockResponse:
        status_code = 200

        def json(self) -> dict:
            return {"candidates": [{"content": {"parts": [{"text": response_text}]}}]}

    class MockAsyncClient:
        def __init__(self, timeout) -> None:
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb) -> None:
            pass

        async def post(self, url, headers, json) -> MockResponse:
            requests.append(json)
            return MockResponse()

    monkeypatch.setattr(gemini.httpx, "AsyncClient", MockAsyncClient)
    return requests


def test_chat_uses_low_thinking_effort_for_gemini_38(monkeypatch) -> None:
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    monkeypatch.setenv("GEMINI_MODEL", "gemini-3.8-flash")
    requests = _mock_success_response(monkeypatch, "Revenue increased.")

    answer = asyncio.run(
        gemini.answer_question(
            {"numeric_summary": {"revenue": {"mean": 20}}},
            "What is the revenue trend?",
            [],
        )
    )

    assert answer == "Revenue increased."
    assert requests[0]["generationConfig"]["thinkingConfig"] == {"thinkingLevel": "low"}
    assert "temperature" not in requests[0]["generationConfig"]
    prompt_text = requests[0]["contents"][0]["parts"][0]["text"]
    assert "aggregate_value" in prompt_text
    assert "time_series" in prompt_text


def test_insights_use_low_thinking_effort_for_gemini_38(monkeypatch) -> None:
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    monkeypatch.setenv("GEMINI_MODEL", "gemini-3.8-flash")
    response_text = (
        '{"executive_summary":"Summary","insights":[],"opportunities":[],'
        '"risks":[],"recommendations":[]}'
    )
    requests = _mock_success_response(monkeypatch, response_text)

    insights = asyncio.run(gemini.generate_insights({}))

    assert insights.executive_summary == "Summary"
    assert requests[0]["generationConfig"]["thinkingConfig"] == {"thinkingLevel": "low"}
    assert requests[0]["generationConfig"]["responseMimeType"] == "application/json"
    schema = requests[0]["generationConfig"]["responseSchema"]
    assert schema["type"] == "OBJECT"
    assert schema["required"] == [
        "executive_summary",
        "insights",
        "opportunities",
        "risks",
        "recommendations",
    ]
    assert "temperature" not in requests[0]["generationConfig"]


def test_insights_retry_once_for_invalid_structured_output(monkeypatch) -> None:
    valid_response = (
        '{"executive_summary":"Recovered summary","insights":[],"opportunities":[],'
        '"risks":[],"recommendations":[]}'
    )
    prompts: list[str] = []

    async def mock_generate(prompt: str, **kwargs) -> str:
        prompts.append(prompt)
        return "not valid JSON" if len(prompts) == 1 else valid_response

    monkeypatch.setattr(gemini, "_generate", mock_generate)

    insights = asyncio.run(gemini.generate_insights({}))

    assert insights.executive_summary == "Recovered summary"
    assert len(prompts) == 2
    assert "did not satisfy the required schema" in prompts[1]


def test_insights_fail_explicitly_after_one_invalid_output_retry(monkeypatch) -> None:
    calls = 0

    async def mock_generate(prompt: str, **kwargs) -> str:
        nonlocal calls
        calls += 1
        return "not valid JSON"

    monkeypatch.setattr(gemini, "_generate", mock_generate)

    with pytest.raises(gemini.GeminiServiceError, match="after one retry") as caught:
        asyncio.run(gemini.generate_insights({}))

    assert caught.value.status_code == 502
    assert calls == 2


def test_temporary_primary_model_failure_uses_fallback(monkeypatch) -> None:
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    monkeypatch.setenv("GEMINI_MODEL", "gemini-3.8-flash")
    monkeypatch.setenv("GEMINI_FALLBACK_MODEL", "gemini-3.5-flash-lite")
    requested_urls: list[str] = []

    class MockResponse:
        def __init__(self, status_code: int) -> None:
            self.status_code = status_code

        def json(self) -> dict:
            return {"candidates": [{"content": {"parts": [{"text": "Revenue increased."}]}}]}

    class MockAsyncClient:
        def __init__(self, timeout) -> None:
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb) -> None:
            pass

        async def post(self, url, headers, json) -> MockResponse:
            requested_urls.append(url)
            return MockResponse(503 if len(requested_urls) == 1 else 200)

    monkeypatch.setattr(gemini.httpx, "AsyncClient", MockAsyncClient)

    answer = asyncio.run(gemini._generate("test prompt"))

    assert answer == "Revenue increased."
    assert "models/gemini-3.8-flash:" in requested_urls[0]
    assert "models/gemini-3.5-flash-lite:" in requested_urls[1]


def test_primary_timeout_uses_fallback(monkeypatch) -> None:
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    monkeypatch.setenv("GEMINI_MODEL", "gemini-3.8-flash")
    monkeypatch.setenv("GEMINI_FALLBACK_MODEL", "gemini-3.5-flash-lite")
    requested_urls: list[str] = []

    class MockResponse:
        status_code = 200

        def json(self) -> dict:
            return {"candidates": [{"content": {"parts": [{"text": "Revenue increased."}]}}]}

    class MockAsyncClient:
        def __init__(self, timeout) -> None:
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb) -> None:
            pass

        async def post(self, url, headers, json) -> MockResponse:
            requested_urls.append(url)
            if len(requested_urls) == 1:
                raise gemini.httpx.ReadTimeout("simulated timeout")
            return MockResponse()

    monkeypatch.setattr(gemini.httpx, "AsyncClient", MockAsyncClient)

    answer = asyncio.run(gemini._generate("test prompt"))

    assert answer == "Revenue increased."
    assert len(requested_urls) == 2
    assert "models/gemini-3.5-flash-lite:" in requested_urls[1]
