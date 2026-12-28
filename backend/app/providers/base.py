from abc import ABC, abstractmethod
from dataclasses import dataclass


class ProviderError(Exception):
    def __init__(self, message: str, *, transient: bool = False, error_class: str = "provider_error"):
        super().__init__(message)
        self.transient = transient
        self.error_class = error_class


@dataclass
class ProviderResponse:
    content: str
    prompt_tokens: int | None = None
    completion_tokens: int | None = None


class ModelProvider(ABC):
    provider_name: str
    model_name: str

    @abstractmethod
    def complete(self, *, system_prompt: str, user_input: str, timeout_s: float) -> ProviderResponse:
        raise NotImplementedError
