from typing import Protocol

import httpx

from app.core.config import get_settings


class LLMUnavailable(RuntimeError):
    pass


class LLM(Protocol):
    name: str

    def generate(self, system: str, prompt: str) -> str: ...


class OllamaLLM:
    def __init__(self, url: str, model: str, timeout: float):
        self.url, self.model, self.timeout, self.name = url.rstrip("/"), model, timeout, f"ollama:{model}"

    def generate(self, system: str, prompt: str) -> str:
        body = {"model": self.model, "stream": False, "options": {"temperature": 0.1},
                "messages": [{"role": "system", "content": system}, {"role": "user", "content": prompt}]}
        try:
            r = httpx.post(f"{self.url}/api/chat", json=body, timeout=self.timeout)
            r.raise_for_status()
            return r.json()["message"]["content"].strip()
        except (httpx.HTTPError, KeyError, ValueError) as e:
            raise LLMUnavailable(f"Ollama generation failed ({self.model}): {e}") from e


class GeminiLLM:
    """Optional cloud provider. NOTE: sends prompt + retrieved text to Google; conflicts with the
    air-gapped deployment goal in the PDF (s.7), so it is opt-in via LLM_PROVIDER=gemini."""

    def __init__(self, key: str, model: str, timeout: float):
        self.key, self.model, self.timeout, self.name = key, model, timeout, f"gemini:{model}"

    def generate(self, system: str, prompt: str) -> str:
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{self.model}:generateContent"
        body = {"systemInstruction": {"parts": [{"text": system}]},
                "contents": [{"role": "user", "parts": [{"text": prompt}]}],
                "generationConfig": {"temperature": 0.1}}
        try:
            r = httpx.post(url, json=body, headers={"x-goog-api-key": self.key}, timeout=self.timeout)
            r.raise_for_status()
            return r.json()["candidates"][0]["content"]["parts"][0]["text"].strip()
        except (httpx.HTTPError, KeyError, IndexError, ValueError) as e:
            raise LLMUnavailable(f"Gemini generation failed: {type(e).__name__}") from e  # never echo URL/key


def get_llm(overrides: dict | None = None) -> LLM:
    """Provider/model come from the environment unless an administrator's saved settings override them (`overrides`).
    The Gemini key only ever comes from the environment."""
    s, o = get_settings(), overrides or {}
    provider = o.get("llm_provider", s.llm_provider)
    if provider == "ollama":
        return OllamaLLM(s.ollama_url, o.get("ollama_llm_model", s.ollama_llm_model), s.llm_timeout_seconds)
    if provider == "gemini":
        if not s.gemini_api_key:
            raise LLMUnavailable("LLM provider is gemini but GEMINI_API_KEY is not set")
        return GeminiLLM(s.gemini_api_key, o.get("gemini_model", s.gemini_model), s.llm_timeout_seconds)
    raise LLMUnavailable("No LLM configured (provider is none)")
