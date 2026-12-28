"""Ollama gateway: structured chat and embeddings."""

from __future__ import annotations

import json
import re
from typing import Any

import httpx

from billsniff.config import (
    EMBEDDING_MODEL,
    MODEL_TEMPERATURE,
    OLLAMA_HOST,
    OLLAMA_IDLE_SECONDS,
    OLLAMA_LOAD_SECONDS,
    OLLAMA_MAX_TOKENS,
)
from billsniff.observability import prompt_fingerprint, timed


class OllamaError(RuntimeError):
    """One model answer failed. Another document may still succeed."""


class OllamaUnavailableError(OllamaError):
    """The server or the model is not there, so no document can succeed."""


def _client(timeout: float | None = None) -> httpx.Client:
    return httpx.Client(base_url=OLLAMA_HOST, timeout=timeout or OLLAMA_LOAD_SECONDS)


def health() -> bool:
    """True if a local Ollama server is reachable."""
    try:
        with _client(3.0) as client:
            return client.get("/api/tags").status_code == 200
    except httpx.HTTPError:
        return False


def installed_models() -> list[str]:
    """Names of the models on the Ollama server."""
    try:
        with _client() as client:
            response = client.get("/api/tags")
            response.raise_for_status()
            return [m["name"] for m in response.json().get("models", [])]
    except httpx.HTTPError as exc:
        raise OllamaError(f"Cannot reach Ollama at {OLLAMA_HOST}: {exc}") from exc


_FENCE = re.compile(r"^\s*```(?:json)?\s*|\s*```\s*$")


def is_installed(wanted: str, installed: list[str]) -> bool:
    """Whether `wanted` would actually run. A bare name means its `:latest` tag."""
    return (wanted if ":" in wanted else f"{wanted}:latest") in installed


def _chat(payload: dict[str, Any], span: dict[str, Any]) -> str:
    """Stream one chat answer, so a stalled model is noticed while it is silent."""
    model = payload["model"]
    options = {**payload["options"], "num_predict": OLLAMA_MAX_TOKENS}
    body = {**payload, "stream": True, "options": options}
    parts: list[str] = []
    last: dict[str, Any] = {}
    try:
        with _client() as client:
            client.post("/api/generate", json={"model": model}).raise_for_status()
        with (
            _client(OLLAMA_IDLE_SECONDS) as client,
            client.stream("POST", "/api/chat", json=body) as response,
        ):
            response.raise_for_status()
            for line in response.iter_lines():
                if not line.strip():
                    continue
                last = json.loads(line)
                if "error" in last:
                    raise OllamaError(f"{model} failed: {last['error']}")
                parts.append(last.get("message", {}).get("content", ""))
    except httpx.ReadTimeout as exc:
        raise OllamaError(
            f"{model} stopped responding (no output for {OLLAMA_IDLE_SECONDS:g}s)"
        ) from exc
    except httpx.HTTPStatusError as exc:
        status = exc.response.status_code
        if status == 404:
            raise OllamaUnavailableError(
                f"model {model} is not installed; run `ollama pull {model}`"
            ) from exc
        kind = OllamaUnavailableError if status < 500 else OllamaError
        raise kind(f"Chat call to {model} failed: {exc}") from exc
    except httpx.HTTPError as exc:
        raise OllamaUnavailableError(
            f"Cannot reach Ollama at {OLLAMA_HOST}: {exc}"
        ) from exc
    except json.JSONDecodeError as exc:
        raise OllamaError(f"{model} returned a malformed stream") from exc

    span["eval_count"] = last.get("eval_count")
    if last.get("done_reason") == "length":
        raise OllamaError(f"{model} hit the {OLLAMA_MAX_TOKENS}-token output limit")
    return "".join(parts)


def chat_json(
    *,
    model: str,
    prompt: str,
    schema: dict[str, Any] | None,
    temperature: float = MODEL_TEMPERATURE,
) -> dict[str, Any]:
    """Ask `model` for JSON, constrained to `schema` when one is given."""
    payload = {
        "model": model,
        "messages": [{"role": "user", "content": prompt}],
        "think": False,
        "options": {"temperature": temperature},
    }
    if schema is not None:
        payload["format"] = schema
    with timed(
        "ollama.chat_json",
        model=model,
        prompt=prompt_fingerprint(prompt),
        prompt_chars=len(prompt),
    ) as span:
        content = _chat(payload, span)

    try:
        parsed: dict[str, Any] = json.loads(_FENCE.sub("", content))
    except json.JSONDecodeError as exc:
        raise OllamaError(
            f"{model} returned content that is not valid JSON: {content[:200]!r}"
        ) from exc
    return parsed


def chat_text(*, model: str, prompt: str, temperature: float) -> str:
    """Ask `model` for plain text."""
    payload = {
        "model": model,
        "messages": [{"role": "user", "content": prompt}],
        "think": False,
        "options": {"temperature": temperature},
    }
    with timed(
        "ollama.chat_text",
        model=model,
        prompt=prompt_fingerprint(prompt),
        prompt_chars=len(prompt),
    ) as span:
        return _chat(payload, span)


def embed(texts: list[str], *, model: str = EMBEDDING_MODEL) -> list[list[float]]:
    """Embed `texts`, preserving order."""
    if not texts:
        return []
    with timed("ollama.embed", model=model, count=len(texts)):
        try:
            with _client() as client:
                response = client.post(
                    "/api/embed", json={"model": model, "input": texts}
                )
                response.raise_for_status()
                body = response.json()
        except httpx.HTTPError as exc:
            raise OllamaUnavailableError(
                f"Embedding call to {model} failed: {exc}"
            ) from exc

    vectors: list[list[float]] = body.get("embeddings", [])
    if len(vectors) != len(texts):
        raise OllamaError(
            f"{model} returned {len(vectors)} embeddings for {len(texts)} inputs"
        )
    return vectors
