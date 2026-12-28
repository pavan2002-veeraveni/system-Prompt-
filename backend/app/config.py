from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    app_env: str = "development"  # "development" | "staging" | "production"
    log_level: str = "INFO"
    database_url: str = "postgresql+psycopg://workbench:workbench@localhost:5432/workbench"
    provider_type: str = "openai_compat"  # "openai_compat" | "fake"
    llm_base_url: str = "https://api.openai.com/v1"
    llm_api_key: str | None = None
    llm_model: str = "gpt-4o-mini"

    # Runtime safeguards
    eval_step_limit: int = 50
    eval_timeout_seconds: float = 15.0
    eval_max_retries: int = 3
    eval_retry_base_delay_s: float = 0.5
    eval_max_input_tokens: int = 4096
    eval_default_threshold: float = 0.90
    retain_raw_evidence_text: bool = False
    auto_init_db: bool = False
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"


settings = Settings()
