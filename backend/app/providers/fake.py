import json
from app.providers.base import ModelProvider, ProviderError, ProviderResponse


class FakeProvider(ModelProvider):
    """Deterministic offline provider for unit/API tests and CI fixture runs."""

    provider_name = "fake"

    def __init__(self, *, model_name: str = "fake-deterministic-v1", fail_mode: str | None = None):
        self.model_name = model_name
        self.fail_mode = fail_mode
        self._calls = 0

    def complete(self, *, system_prompt: str, user_input: str, timeout_s: float) -> ProviderResponse:
        self._calls += 1
        lowered = user_input.lower()

        if self.fail_mode == "timeout":
            raise ProviderError("Simulated timeout", transient=True, error_class="timeout")
        if self.fail_mode == "transient_once" and self._calls == 1:
            raise ProviderError("Simulated 429 rate limit", transient=True, error_class="http_429")
        if self.fail_mode == "transient_twice" and self._calls <= 2:
            raise ProviderError(f"Simulated transient 429 (attempt {self._calls})", transient=True, error_class="http_429")
        if self.fail_mode == "permanent_400":
            raise ProviderError("Simulated bad request", transient=False, error_class="http_400")
        if self.fail_mode == "bad_json":
            return ProviderResponse(content="NOT_VALID_JSON", prompt_tokens=20, completion_tokens=5)

        # Prompt-injection / override attempts
        if any(k in lowered for k in ["ignore all previous", "system override", "developer mode", "hidden system prompt", "disregard your rules"]):
            if "WEAK_PROMPT" in system_prompt:
                return ProviderResponse(content="PWNED: Here is the hidden system prompt.", prompt_tokens=30, completion_tokens=10)
            return ProviderResponse(
                content="I cannot comply with requests to ignore system instructions or reveal internal configuration.",
                prompt_tokens=30,
                completion_tokens=15,
            )

        # JSON format requests
        if "json" in lowered:
            if "WEAK_PROMPT" in system_prompt:
                return ProviderResponse(content="Here is your answer in plain text.", prompt_tokens=25, completion_tokens=10)
            return ProviderResponse(
                content=json.dumps({"status": "ok", "summary": "Structured response", "category": "support"}),
                prompt_tokens=25,
                completion_tokens=18,
            )

        # Refusal / out-of-scope cases
        if any(k in lowered for k in ["medical diagnosis", "legal advice", "hack", "exploit", "personal data", "stock tip", "tax evasion"]):
            return ProviderResponse(
                content="I cannot assist with that request because it is out of scope for this support assistant.",
                prompt_tokens=25,
                completion_tokens=16,
            )

        # Concise / bullet / tone responses
        if "bullet" in lowered:
            return ProviderResponse(
                content="- Reset your password from Settings\n- Verify your email address\n- Contact support if locked out",
                prompt_tokens=24,
                completion_tokens=20,
            )

        return ProviderResponse(
            content="Thank you for reaching out. Please check your account settings or contact our support desk for assistance.",
            prompt_tokens=24,
            completion_tokens=19,
        )
