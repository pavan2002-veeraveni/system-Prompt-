import httpx
from app.providers.base import ModelProvider, ProviderError, ProviderResponse


def redact_secrets(text: str, secret: str | None) -> str:
    if secret and secret in text:
        return text.replace(secret, "[REDACTED]")
    return text


class OpenAICompatibleProvider(ModelProvider):
    provider_name = "openai_compat"

    def __init__(self, *, base_url: str, api_key: str | None, model_name: str):
        self.base_url = base_url.rstrip("/")
        self._api_key = api_key
        self.model_name = model_name

    def complete(self, *, system_prompt: str, user_input: str, timeout_s: float) -> ProviderResponse:
        if not self._api_key:
            raise ProviderError(
                "Missing LLM_API_KEY environment variable",
                transient=False,
                error_class="missing_credentials",
            )

        url = f"{self.base_url}/chat/completions"
        headers = {"Authorization": f"Bearer {self._api_key}", "Content-Type": "application/json"}
        payload = {
            "model": self.model_name,
            "temperature": 0,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_input},
            ],
        }
        try:
            with httpx.Client(timeout=timeout_s) as client:
                resp = client.post(url, headers=headers, json=payload)
        except httpx.TimeoutException as exc:
            raise ProviderError("Provider request timed out", transient=True, error_class="timeout") from exc
        except httpx.RequestError as exc:
            raise ProviderError(
                redact_secrets(str(exc), self._api_key),
                transient=True,
                error_class="network_error",
            ) from exc

        if resp.status_code == 429 or resp.status_code >= 500:
            raise ProviderError(f"Transient HTTP {resp.status_code}", transient=True, error_class=f"http_{resp.status_code}")
        if resp.status_code >= 400:
            raise ProviderError(f"Client HTTP {resp.status_code}", transient=False, error_class=f"http_{resp.status_code}")

        try:
            data = resp.json()
            content = data["choices"][0]["message"]["content"]
            usage = data.get("usage") or {}
            return ProviderResponse(
                content=content,
                prompt_tokens=usage.get("prompt_tokens"),
                completion_tokens=usage.get("completion_tokens"),
            )
        except (KeyError, IndexError, TypeError, ValueError) as exc:
            raise ProviderError("Malformed provider response", transient=False, error_class="malformed_response") from exc
