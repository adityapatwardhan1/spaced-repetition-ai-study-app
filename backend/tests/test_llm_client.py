"""OpenRouter client behaviour: schema enforcement, retries, batching, accounting."""

import httpx
import pytest
from openai import APIConnectionError, APIStatusError, BadRequestError, RateLimitError

from app.config import settings
from app.llm.client import LLMError, MissingAPIKey, OpenRouterClient, Usage

REQUEST = httpx.Request("POST", "https://openrouter.ai/api/v1/chat/completions")


def status_error(code: int) -> APIStatusError:
    response = httpx.Response(code, request=REQUEST)
    cls = BadRequestError if code == 400 else APIStatusError
    return cls("boom", response=response, body=None)


class FakeUsage:
    def __init__(self, prompt=11, completion=7):
        self.prompt_tokens = prompt
        self.completion_tokens = completion


class FakeMessage:
    def __init__(self, content):
        self.content = content


class FakeChoice:
    def __init__(self, content):
        self.message = FakeMessage(content)


class FakeCompletion:
    def __init__(self, content, usage=None, model="stub/model"):
        self.choices = [FakeChoice(content)] if content is not None else []
        self.usage = usage
        self.model = model


class FakeEmbedding:
    def __init__(self, index, vector):
        self.index = index
        self.embedding = vector


class FakeEmbeddingResponse:
    def __init__(self, rows, usage=None):
        self.data = rows
        self.usage = usage


class FakeOpenAI:
    """Stands in for the OpenAI SDK object, recording every request."""

    def __init__(self, *, completions=None, embeddings=None):
        self.completion_calls: list[dict] = []
        self.embedding_calls: list[dict] = []
        self._completions = list(completions or [])
        self._embeddings = list(embeddings or [])

        outer = self

        class Completions:
            def create(self, **kwargs):
                outer.completion_calls.append(kwargs)
                return outer._next(outer._completions)

        class Chat:
            completions = Completions()

        class Embeddings:
            def create(self, **kwargs):
                outer.embedding_calls.append(kwargs)
                return outer._next(outer._embeddings)

        self.chat = Chat()
        self.embeddings = Embeddings()

    @staticmethod
    def _next(queue):
        result = queue.pop(0) if len(queue) > 1 else queue[0]
        if isinstance(result, Exception):
            raise result
        return result


@pytest.fixture
def no_sleep(monkeypatch):
    slept: list[float] = []
    monkeypatch.setattr("app.llm.client.time.sleep", slept.append)
    return slept


def make_client(fake: FakeOpenAI) -> OpenRouterClient:
    client = OpenRouterClient(api_key="test-key")
    client._client = fake
    return client


SCHEMA = {
    "type": "object",
    "properties": {"answer": {"type": "string"}},
    "required": ["answer"],
    "additionalProperties": False,
}


def call_structured(client: OpenRouterClient):
    return client.structured(
        model="stub/model",
        system="be terse",
        user="hello",
        schema=SCHEMA,
        schema_name="demo",
    )


# ----------------------------------------------------------------- structured


def test_structured_parses_json_and_usage():
    fake = FakeOpenAI(completions=[FakeCompletion('{"answer": "42"}', FakeUsage())])
    result = call_structured(make_client(fake))
    assert result.data == {"answer": "42"}
    assert (result.usage.prompt_tokens, result.usage.completion_tokens) == (11, 7)
    assert result.model == "stub/model"


def test_structured_unwraps_markdown_fences():
    fake = FakeOpenAI(
        completions=[FakeCompletion('```json\n{"answer": "42"}\n```')]
    )
    assert call_structured(make_client(fake)).data == {"answer": "42"}


def test_structured_wraps_a_bare_array_into_the_schema_root():
    """Free models often ignore the object wrapper and return just [...]."""
    schema = {
        "type": "object",
        "properties": {
            "concepts": {"type": "array", "items": {"type": "object"}},
        },
        "required": ["concepts"],
        "additionalProperties": False,
    }
    fake = FakeOpenAI(
        completions=[
            FakeCompletion('[{"name": "Entropy", "kind": "term", "one_line_summary": "x", "salience": 0.9}]')
        ]
    )
    client = make_client(fake)
    result = client.structured(
        model="stub/model",
        system="extract",
        user="passage",
        schema=schema,
        schema_name="concept_extraction",
    )
    assert isinstance(result.data, dict)
    assert result.data["concepts"][0]["name"] == "Entropy"


def test_structured_rejects_a_bare_array_when_the_schema_is_not_a_single_list():
    fake = FakeOpenAI(completions=[FakeCompletion('["a", "b"]')])
    with pytest.raises(LLMError, match="object|list"):
        call_structured(make_client(fake))


def test_structured_requests_a_strict_schema_from_a_capable_provider():
    fake = FakeOpenAI(completions=[FakeCompletion('{"answer": "42"}')])
    call_structured(make_client(fake))
    sent = fake.completion_calls[0]
    assert sent["response_format"]["type"] == "json_schema"
    assert sent["response_format"]["json_schema"]["strict"] is True
    assert sent["response_format"]["json_schema"]["schema"] == SCHEMA
    # Without require_parameters OpenRouter may silently pick a provider that
    # ignores the schema.
    assert sent["extra_body"]["provider"]["require_parameters"] is True


def test_structured_sends_system_and_user_messages():
    fake = FakeOpenAI(completions=[FakeCompletion('{"answer": "42"}')])
    call_structured(make_client(fake))
    messages = fake.completion_calls[0]["messages"]
    assert [m["role"] for m in messages] == ["system", "user"]
    assert messages[0]["content"] == "be terse"


def test_empty_content_is_an_error():
    fake = FakeOpenAI(completions=[FakeCompletion("   ")])
    with pytest.raises(LLMError, match="empty content"):
        call_structured(make_client(fake))


def test_missing_choices_is_an_error():
    fake = FakeOpenAI(completions=[FakeCompletion(None)])
    with pytest.raises(LLMError):
        call_structured(make_client(fake))


def test_non_json_content_reports_a_snippet():
    fake = FakeOpenAI(completions=[FakeCompletion("Sure! Here you go: answer = 42")])
    with pytest.raises(LLMError, match="non-JSON"):
        call_structured(make_client(fake))


def test_response_without_usage_still_succeeds():
    fake = FakeOpenAI(completions=[FakeCompletion('{"answer": "42"}', usage=None)])
    assert call_structured(make_client(fake)).usage == Usage()


# --------------------------------------------------------------------- retries


def test_rate_limits_are_retried(no_sleep):
    fake = FakeOpenAI(
        completions=[
            RateLimitError("slow down", response=httpx.Response(429, request=REQUEST), body=None),
            FakeCompletion('{"answer": "42"}'),
        ]
    )
    assert call_structured(make_client(fake)).data == {"answer": "42"}
    assert len(fake.completion_calls) == 2
    assert no_sleep, "a retry should back off before trying again"


def test_connection_errors_are_retried(no_sleep):
    fake = FakeOpenAI(
        completions=[APIConnectionError(request=REQUEST), FakeCompletion('{"answer": "42"}')]
    )
    assert call_structured(make_client(fake)).data == {"answer": "42"}


def test_timeouts_are_retried(no_sleep):
    fake = FakeOpenAI(
        completions=[httpx.TimeoutException("timed out"), FakeCompletion('{"answer": "42"}')]
    )
    assert call_structured(make_client(fake)).data == {"answer": "42"}


def test_server_errors_are_retried(no_sleep):
    fake = FakeOpenAI(completions=[status_error(503), FakeCompletion('{"answer": "42"}')])
    assert call_structured(make_client(fake)).data == {"answer": "42"}


def test_client_errors_are_not_retried(no_sleep):
    """A 400 means the request is wrong; retrying it just burns time."""
    fake = FakeOpenAI(completions=[status_error(400), FakeCompletion('{"answer": "42"}')])
    with pytest.raises(LLMError):
        call_structured(make_client(fake))
    assert len(fake.completion_calls) == 1
    assert no_sleep == []


def test_retries_give_up_after_the_configured_limit(no_sleep):
    fake = FakeOpenAI(
        completions=[
            RateLimitError("slow down", response=httpx.Response(429, request=REQUEST), body=None)
        ]
    )
    with pytest.raises(LLMError, match="attempts"):
        call_structured(make_client(fake))
    assert len(fake.completion_calls) == settings.llm_max_retries


def test_backoff_is_capped(no_sleep, monkeypatch):
    monkeypatch.setattr(settings, "llm_max_retries", 8)
    fake = FakeOpenAI(completions=[APIConnectionError(request=REQUEST)])
    with pytest.raises(LLMError):
        call_structured(make_client(fake))
    assert max(no_sleep) <= 31.0


# ------------------------------------------------------------------ embeddings


def vectors(count: int, dims: int) -> FakeEmbeddingResponse:
    return FakeEmbeddingResponse(
        [FakeEmbedding(i, [0.1] * dims) for i in range(count)], FakeUsage(prompt=5, completion=0)
    )


def test_embed_returns_one_vector_per_input():
    dims = settings.embedding_dimensions
    fake = FakeOpenAI(embeddings=[vectors(3, dims)])
    out, usage = make_client(fake).embed(["a", "b", "c"])
    assert len(out) == 3
    assert all(len(v) == dims for v in out)
    assert usage.prompt_tokens == 5


def test_embed_pins_the_dimension_and_model():
    fake = FakeOpenAI(embeddings=[vectors(1, settings.embedding_dimensions)])
    make_client(fake).embed(["a"])
    sent = fake.embedding_calls[0]
    assert sent["dimensions"] == settings.embedding_dimensions
    assert sent["model"] == settings.openrouter_model_embedding


def test_embed_batches_large_inputs(monkeypatch):
    monkeypatch.setattr(settings, "embedding_batch_size", 2)
    dims = settings.embedding_dimensions
    fake = FakeOpenAI(embeddings=[vectors(2, dims), vectors(2, dims), vectors(1, dims)])
    out, _ = make_client(fake).embed([f"text {i}" for i in range(5)])
    assert len(out) == 5
    assert [len(call["input"]) for call in fake.embedding_calls] == [2, 2, 1]


def test_embed_replaces_blank_inputs():
    """Some providers reject an empty string outright."""
    fake = FakeOpenAI(embeddings=[vectors(2, settings.embedding_dimensions)])
    make_client(fake).embed(["", "   "])
    assert fake.embedding_calls[0]["input"] == [" ", " "]


def test_embed_restores_provider_ordering():
    dims = settings.embedding_dimensions
    shuffled = FakeEmbeddingResponse(
        [
            FakeEmbedding(1, [0.2] * dims),
            FakeEmbedding(0, [0.1] * dims),
        ]
    )
    out, _ = make_client(FakeOpenAI(embeddings=[shuffled])).embed(["first", "second"])
    assert out[0][0] == pytest.approx(0.1)
    assert out[1][0] == pytest.approx(0.2)


def test_wrong_dimension_fails_loudly():
    fake = FakeOpenAI(embeddings=[vectors(1, 8)])
    with pytest.raises(LLMError, match="OPENROUTER_MODEL_EMBEDDING"):
        make_client(fake).embed(["a"])


def test_embedding_nothing_costs_nothing():
    fake = FakeOpenAI()
    assert make_client(fake).embed([]) == ([], Usage())
    assert fake.embedding_calls == []


# ------------------------------------------------------------------ api key


def test_missing_api_key_raises_a_useful_error(monkeypatch):
    monkeypatch.setattr(settings, "openrouter_api_key", "")
    with pytest.raises(MissingAPIKey, match=".env"):
        _ = OpenRouterClient().client


def test_usage_accumulates():
    total = Usage()
    total += Usage(prompt_tokens=10, completion_tokens=4, cost_usd=0.01)
    total += Usage(prompt_tokens=5, completion_tokens=1, cost_usd=0.02)
    assert (total.prompt_tokens, total.completion_tokens) == (15, 5)
    assert total.cost_usd == pytest.approx(0.03)
