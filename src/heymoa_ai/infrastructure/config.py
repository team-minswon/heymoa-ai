"""환경변수 설정."""

from pydantic_settings import BaseSettings, SettingsConfigDict

DEFAULT_DATABASE_URL = "postgresql+psycopg://heymoa:heymoa@localhost:5432/heymoa_ai"


class Settings(BaseSettings):
    """`.env`와 환경변수에서 읽는다. 환경변수가 우선한다.

    psycopg3는 같은 URL로 동기·비동기를 둘 다 처리한다 —
    Alembic(동기)과 앱(비동기)이 URL 하나를 공유한다.
    """

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = DEFAULT_DATABASE_URL
    db_echo: bool = False
