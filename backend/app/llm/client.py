import json
import logging
import random
import re
import time
from dataclasses import dataclass, field
from typing import Any

import httpx
from openai import APIConnectionError, APIStatusError, OpenAI, RateLimitError

from app.config import settings

log = logging.getLogger(__name__)

_FENCE_RE = re.compile(
    r"^\s*```(?:json|JSON)?\s*\n?(.*?)\n?\s*```\s*$",
    re.DOTALL,
)


class LLMError(RuntimeError):
    def __init__(self, message: str, *, raw_content: str | None = None) -> None:
        super().__init__(message)
        self.raw_content = raw_content


class MissingAPIKey(LLMError):
    pass


@dataclass
class Usage:
    prompt_tokens: int = 0
    completion_tokens: int = 0
    cost_usd: float = 0.0

    def __iadd__(self, other: "Usage") -> "Usage":
        self.prompt_tokens += other.prompt_tokens
        self.completion_tokens += other.completion_tokens
        self.cost_usd += other.cost_usd
        return self


@dataclass
class StructuredResult:
    data: Any
    usage: Usage = field(default_factory=Usage)
    model: str = ""


@dataclass
class ChatResult:
    content: str
    usage: Usage = field(default_factory=Usage)
    model: str = ""


def _strip_json_fences(content: str) -> str:
    """Models sometimes wrap JSON in ```json ... ``` despite the schema request."""
    text = (content or "").strip()
    match = _FENCE_RE.match(text)
    return match.group(1).strip() if match else text


def _array_root_key(schema: dict) -> str | None:
    """If the schema is an object with exactly one array property, return its name."""
    if not isinstance(schema, dict) or schema.get("type") != "object":
        return None
    props = schema.get("properties") or {}
    array_keys = [
        key
        for key, spec in props.items()
        if isinstance(spec, dict) and spec.get("type") == "array"
    ]
    if len(array_keys) == 1 and len(props) == 1:
        return array_keys[0]
    return None


def _coerce_structured_object(data: Any, *, schema: dict, schema_name: str) -> dict:
    """Normalize free-model drift: bare arrays → `{list_key: [...]}`."""
    if isinstance(data, dict):
        return data
    if isinstance(data, list):
        key = _array_root_key(schema)
        if key is not None:
            log.info(
                "structured(%s) returned a bare list; wrapping as {%s: [...]}",
                schema_name,
                key,
            )
            return {key: data}
        raise LLMError(
            f"structured({schema_name}) expected a JSON object but got a list. "
            "The model ignored the schema wrapper."
        )
    raise LLMError(
        f"structured({schema_name}) expected a JSON object, got {type(data).__name__}"
    )


def _require_key() -> str:
    if not settings.openrouter_api_key:
        raise MissingAPIKey(
            "OPENROUTER_API_KEY is not set. Copy .env.example to .env and add your key."
        )
    return settings.openrouter_api_key


class OpenRouterClient:
    """Thin wrapper over the OpenAI SDK pointed at OpenRouter.

    Adds three things the raw SDK does not give us: strict-schema enforcement
    routed only to providers that actually support it, batched embeddings at a
    fixed dimension, and usage accounting.
    """

    def __init__(self, api_key: str | None = None) -> None:
        self._api_key = api_key
        self._client: OpenAI | None = None

    @property
    def client(self) -> OpenAI:
        if self._client is None:
            self._client = OpenAI(
                api_key=self._api_key or _require_key(),
                base_url=settings.openrouter_base_url,
                timeout=settings.llm_timeout_seconds,
                max_retries=0,  # retries handled here so backoff covers schema failures too
                default_headers={
                    # OpenRouter uses these for attribution on the model rankings.
                    "HTTP-Referer": "http://localhost:5173",
                    "X-Title": settings.openrouter_app_title,
                },
            )
        return self._client

    def _with_retries(self, fn, *, what: str):
        last: Exception | None = None
        for attempt in range(1, settings.llm_max_retries + 1):
            try:
                return fn()
            except (RateLimitError, APIConnectionError, httpx.TimeoutException) as exc:
                last = exc
                sleep = min(30.0, 2**attempt) + random.uniform(0, 1)
                log.warning(
                    "%s failed (%s), retry %s/%s in %.1fs",
                    what, type(exc).__name__, attempt, settings.llm_max_retries, sleep,
                )
                time.sleep(sleep)
            except APIStatusError as exc:
                # 5xx is worth retrying; a 4xx means the request itself is wrong.
                if exc.status_code and 500 <= exc.status_code < 600:
                    last = exc
                    sleep = min(30.0, 2**attempt) + random.uniform(0, 1)
                    log.warning("%s got %s, retry in %.1fs", what, exc.status_code, sleep)
                    time.sleep(sleep)
                    continue
                raise LLMError(f"{what} failed: {exc}") from exc
        raise LLMError(f"{what} failed after {settings.llm_max_retries} attempts: {last}")

    def structured(
        self,
        *,
        model: str,
        system: str,
        user: str,
        schema: dict,
        schema_name: str,
        temperature: float = 0.3,
        max_tokens: int | None = None,
    ) -> StructuredResult:
        """Chat completion constrained to a strict JSON schema."""

        def _call():
            return self.client.chat.completions.create(
                model=model,
                messages=[
                    {"role": "system", "content": system},
                    {"role": "user", "content": user},
                ],
                temperature=temperature,
                max_tokens=max_tokens,
                response_format={
                    "type": "json_schema",
                    "json_schema": {
                        "name": schema_name,
                        "strict": True,
                        "schema": schema,
                    },
                },
                extra_body={
                    # Without this, OpenRouter may route to a provider that ignores
                    # the schema and silently degrades to loose JSON.
                    "provider": {"require_parameters": True},
                },
            )

        resp = self._with_retries(_call, what=f"structured({schema_name})")

        choice = resp.choices[0] if resp.choices else None
        content = (choice.message.content if choice and choice.message else None) or ""
        if not content.strip():
            raise LLMError(f"structured({schema_name}) returned empty content")

        try:
            data = json.loads(_strip_json_fences(content))
        except json.JSONDecodeError as exc:
            snippet = content[:500]
            raise LLMError(
                f"structured({schema_name}) returned non-JSON content: {snippet!r}",
                raw_content=content,
            ) from exc

        try:
            data = _coerce_structured_object(data, schema=schema, schema_name=schema_name)
        except LLMError as exc:
            exc.raw_content = content
            raise

        usage = Usage()
        if resp.usage:
            usage.prompt_tokens = resp.usage.prompt_tokens or 0
            usage.completion_tokens = resp.usage.completion_tokens or 0
        return StructuredResult(data=data, usage=usage, model=getattr(resp, "model", model))

    def chat_multimodal(
        self,
        *,
        model: str,
        system: str,
        user_content: list[dict[str, Any]],
        temperature: float = 0.0,
        max_tokens: int | None = None,
    ) -> ChatResult:
        """Chat completion with multimodal user content (text + images)."""

        def _call():
            return self.client.chat.completions.create(
                model=model,
                messages=[
                    {"role": "system", "content": system},
                    {"role": "user", "content": user_content},
                ],
                temperature=temperature,
                max_tokens=max_tokens,
            )

        resp = self._with_retries(_call, what="chat_multimodal")
        choice = resp.choices[0] if resp.choices else None
        content = (choice.message.content if choice and choice.message else None) or ""
        usage = Usage()
        if resp.usage:
            usage.prompt_tokens = resp.usage.prompt_tokens or 0
            usage.completion_tokens = resp.usage.completion_tokens or 0
        return ChatResult(content=content, usage=usage, model=getattr(resp, "model", model))

    def embed(
        self, texts: list[str], *, model: str | None = None
    ) -> tuple[list[list[float]], Usage]:
        """Embed a list of texts, batching to stay within request limits."""
        if not texts:
            return [], Usage()

        model = model or settings.openrouter_model_embedding
        out: list[list[float]] = []
        usage = Usage()

        for start in range(0, len(texts), settings.embedding_batch_size):
            batch = texts[start : start + settings.embedding_batch_size]
            # Empty strings are rejected by some providers.
            batch = [t if t.strip() else " " for t in batch]

            def _call(b=batch):
                return self.client.embeddings.create(
                    model=model,
                    input=b,
                    dimensions=settings.embedding_dimensions,
                )

            resp = self._with_retries(_call, what="embed")
            ordered = sorted(resp.data, key=lambda d: d.index)
            for row in ordered:
                vec = list(row.embedding)
                if len(vec) != settings.embedding_dimensions:
                    raise LLMError(
                        f"Embedding model returned {len(vec)} dims, expected "
                        f"{settings.embedding_dimensions}. Check OPENROUTER_MODEL_EMBEDDING."
                    )
                out.append(vec)
            if resp.usage:
                usage.prompt_tokens += getattr(resp.usage, "prompt_tokens", 0) or 0

        return out, usage

    def models_supporting_structured_output(self) -> set[str]:
        """Model ids whose providers enforce json_schema, used for startup validation."""
        url = f"{settings.openrouter_base_url}/models?supported_parameters=structured_outputs"
        headers = {"Authorization": f"Bearer {self._api_key or _require_key()}"}
        with httpx.Client(timeout=20.0) as http:
            resp = http.get(url, headers=headers)
            resp.raise_for_status()
            payload = resp.json()
        return {m["id"] for m in payload.get("data", []) if "id" in m}


_client: OpenRouterClient | None = None


def get_client() -> OpenRouterClient:
    global _client
    if _client is None:
        _client = OpenRouterClient()
    return _client
