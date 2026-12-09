from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Evalcrest's configuration, read from the environment and .env."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    studybuddy_url: str = "http://127.0.0.1:8000"
    studybuddy_username: str
    studybuddy_password: SecretStr
    studybuddy_document_id: int = Field(ge=1)
    studybuddy_timeout_s: float = Field(default=60.0, gt=0)
    groq_api_key: SecretStr | None = None
    groq_base_url: str = "https://api.groq.com/openai/v1"
    openrouter_api_key: SecretStr | None = None
    openrouter_base_url: str = "https://openrouter.ai/api/v1"
    designer_model: str = "openai/gpt-oss-120b"
    judge_model: str = "nvidia/nemotron-3-ultra-550b-a55b:free"
    llm_timeout_s: float = Field(default=30.0, gt=0)
    run_budget_usd: float = Field(default=1.0, gt=0)
