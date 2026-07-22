"""환경변수 설정."""

from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict

DEFAULT_DATABASE_URL = "postgresql+psycopg://heymoa:heymoa@localhost:5432/heymoa_ai"


class Settings(BaseSettings):
    """`.env`와 환경변수에서 읽습니다. 환경변수가 우선합니다.

    psycopg3는 같은 URL로 동기·비동기를 둘 다 처리해서
    Alembic(동기)과 앱(비동기)이 URL 하나를 공유합니다.
    """

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = DEFAULT_DATABASE_URL
    db_echo: bool = False

    llm_provider: Literal["openai", "vllm", "bedrock"] = "openai"
    llm_model: str = "gpt-5"
    llm_base_url: str | None = None
    """vLLM일 때만 씁니다. OpenAI 호환 엔드포인트라 주소만 바꾸면 됩니다."""
    openai_api_key: str = ""

    analysis_workers: int = 2
    """동시 LLM 요청은 이 값 × 3입니다. provider rate limit을 보고 조정하세요."""
    callback_timeout_seconds: float = 10.0
