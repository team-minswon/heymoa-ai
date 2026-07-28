"""환경변수 설정."""

import os
from typing import Literal

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, PydanticBaseSettingsSource, SettingsConfigDict

from heymoa_ai.infrastructure.aws_secrets import AwsSecretsSource

DEFAULT_DATABASE_URL = "postgresql+psycopg://heymoa:heymoa@localhost:5432/heymoa_ai"


class Settings(BaseSettings):
    """`.env`와 환경변수에서 읽습니다. 환경변수가 우선합니다.

    psycopg3는 같은 URL로 동기·비동기를 둘 다 처리해서
    Alembic(동기)과 앱(비동기)이 URL 하나를 공유합니다.
    """

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    app_env: Literal["local", "dev", "prod"] = "local"
    """`prod`일 때만 Secrets Manager를 읽습니다. 기본이 `local`이라 안 정하면 지금 그대로입니다.

    `dev`는 CI와 통합테스트 자리입니다. 서버가 따로 없고 환경변수로만 설정합니다 —
    dev 인스턴스를 띄우는 순간이 이 구분을 다시 볼 시점입니다.
    """

    @classmethod
    def settings_customise_sources(
        cls,
        settings_cls: type[BaseSettings],
        init_settings: PydanticBaseSettingsSource,
        env_settings: PydanticBaseSettingsSource,
        dotenv_settings: PydanticBaseSettingsSource,
        file_secret_settings: PydanticBaseSettingsSource,
    ) -> tuple[PydanticBaseSettingsSource, ...]:
        """`prod`에서만 Secrets Manager를 끼웁니다.

        `app_env` 필드가 아니라 `os.environ`을 직접 보는 이유는, 소스를 정하는 이 시점에는
        아직 어떤 소스도 평가되지 않아서 필드 값을 알 수 없기 때문입니다.

        시크릿을 환경변수보다 **아래**에 둡니다. 잘못된 값이 시크릿에 들어갔을 때
        재배포 없이 환경변수로 덮을 자리를 남겨둬야 합니다.
        """
        if os.environ.get("APP_ENV") != "prod":
            return (init_settings, env_settings, dotenv_settings, file_secret_settings)
        return (
            init_settings,
            env_settings,
            AwsSecretsSource(settings_cls),
            dotenv_settings,
            file_secret_settings,
        )

    database_url: str = DEFAULT_DATABASE_URL
    db_echo: bool = False

    log_level: str = "INFO"
    """루트 로거 레벨입니다. uvicorn 로거는 `propagate: false`라 자기 레벨을 따로 씁니다.

    `LOG_LEVEL=debug`처럼 소문자로 줘도 받습니다 — 환경변수를 소문자로 쓰는 관행이 흔한데,
    그대로 넘기면 `setLevel`이 `Unknown level`로 터져서 **로그 수준을 바꾸려다 기동이 죽습니다.**
    """

    log_dir: str | None = None
    """비면 파일 로깅을 하지 않습니다. 운영에서만 채웁니다 (`/var/log/heymoa-ai`).

    이 파일은 **포렌식 사본**입니다. OTLP로 보내던 로그가 유실되면 ssh로 이것을 읽는 것이
    유일한 복구 수단이고, **Grafana로 백필되지는 않습니다** (APP-248 항목 2).

    로컬·테스트에서 기본이 `None`인 이유는 `/var/log`에 쓰려다 권한으로 죽는 것이 기본
    동작이 되면 안 되기 때문입니다.
    """

    @field_validator("log_level")
    @classmethod
    def _normalize_level(cls, value: str) -> str:
        level = value.strip().upper()
        if level not in ("CRITICAL", "ERROR", "WARNING", "INFO", "DEBUG", "NOTSET"):
            raise ValueError(f"로그 레벨이 아니다: {value!r}")
        return level

    llm_provider: Literal["openai", "vllm", "bedrock"] = "openai"
    llm_model: str = "gpt-5"
    llm_base_url: str | None = None
    """vLLM일 때만 씁니다. OpenAI 호환 엔드포인트라 주소만 바꾸면 됩니다."""
    llm_reasoning_effort: str | None = None
    """추론 모델이 답하기 전에 얼마나 생각하나. `minimal`·`low`·`medium`·`high`입니다.

    **첫 토큰 지연을 조절하는 유일한 손잡이입니다.** gpt-5는 추론이 끝날 때까지 토큰을
    하나도 안 내서, 이 구간이 곧 유저가 빈 화면을 보는 시간입니다.

    **기본은 `None`이고 그때는 provider에 아예 안 보냅니다.** 빈 문자열을 보내면 요청이
    거절되고, 임의의 기본값을 우리가 정하면 모델을 바꿀 때 그 값이 조용히 따라다닙니다.

    이 값은 **분석**에 걸립니다. 채팅은 아래 `llm_chat_reasoning_effort`가 따로 정합니다.
    """
    llm_chat_reasoning_effort: str | None = "low"
    """채팅만의 추론 강도. 비우면 위 값을 따릅니다.

    **분석과 갈라놓는 이유는 기다리는 사람이 다르기 때문입니다.** 분석은 배치라 몇십 초가
    더 걸려도 아무도 안 보고 있고 품질이 우선입니다. 채팅은 사람이 화면 앞에서 빈 칸을
    보며 기다립니다.

    같은 질문·같은 전사(300줄)로 잰 값입니다 (APP-236).

    | effort | TTFT | 총 |
    |---|---|---|
    | 기본값(medium) | 15.7s | 18.6s |
    | `low` | **3.6s** | 8.1s |
    | `minimal` | 1.6s | 3.7s |

    `low`를 기본으로 둡니다. `minimal`이 더 빠르지만 여러 단계를 밟아야 하는 질문에서
    답이 얕아질 위험이 있고, 그것을 잡아줄 semantic 품질 게이트가 지금 skip 상태입니다
    (APP-179). 게이트가 살아나면 `minimal`을 다시 재보세요.
    """
    openai_api_key: SecretStr = SecretStr("")
    """`SecretStr`인 이유 — 평문 `str`이면 `Settings`를 찍는 순간 키가 그대로 나옵니다.

    로그 한 줄, 예외 메시지 하나로 새기에 충분합니다. 값을 쓸 땐 `.get_secret_value()`.
    """

    embedding_model: str = "text-embedding-3-small"
    """전사 임베딩 모델입니다. **차원은 설정으로 안 뺍니다** — 바꾸면 마이그레이션도
    같이 바뀌어서 두 곳이 갈라집니다. 모델을 바꾸려면 마이그레이션과 함께 바꿉니다.
    """

    langfuse_public_key: SecretStr = SecretStr("")
    """비어 있으면 트레이싱을 아예 붙이지 않습니다 — 키가 곧 스위치라 별도 on/off 플래그가 없습니다."""
    langfuse_secret_key: SecretStr = SecretStr("")
    langfuse_base_url: str = "https://cloud.langfuse.com"
    langfuse_environment: str = "development"
    """`Settings`를 거치는 이유 — `Settings`는 `.env`를 읽어도 `os.environ`에는 넣지 않는데,
    Langfuse SDK는 `os.environ`만 봅니다. 그래서 값을 읽어 클라이언트 생성자에 직접 넘깁니다.
    """

    heymoa_server_base_url: str = "http://localhost:8080"
    """채팅 컨텍스트를 당겨오는 heymoa-server 주소입니다. 내부망이라 스킴은 http로 둡니다."""
    internal_token: SecretStr = SecretStr("")
    """내부 조회 API의 공유 시크릿입니다. 두 경로가 `X-Internal-Token`으로 요구합니다.

    `SecretStr`인 이유는 `openai_api_key`와 같습니다 — 평문이면 `Settings`를 찍는 순간 샙니다.
    """

    analysis_workers: int = Field(default=2, ge=1)
    """동시 LLM 요청은 이 값 × 3입니다. provider rate limit을 보고 조정하세요.

    0이면 소비자가 하나도 안 뜨는데 API는 202를 계속 돌려주고, 쌓인 요청은 아무도
    처리하지 않은 채 종료 때 `queue.join()`이 영영 안 끝납니다. 그래서 여기서 막습니다.
    """
    callback_timeout_seconds: float = 10.0
    approval_timeout_seconds: float = 300.0
    """쓰기 도구 승인 대기 상한입니다. **만료는 거절이지 오류가 아닙니다** — 계약이 그렇게 정했습니다.

    이 시간 동안 SSE 연결 하나가 붙들려 있습니다. 너무 길면 연결이 쌓이고,
    너무 짧으면 유저가 승인 카드를 보기 전에 만료됩니다.
    """
