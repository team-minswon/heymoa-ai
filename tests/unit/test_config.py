"""설정이 **우리 규칙**대로 읽는가.

pydantic 자체 동작(기본값이 있다·타입을 강제한다·환경변수가 기본값을 덮는다)은 검증하지
않습니다. 그건 라이브러리가 보장하고 우리가 깨뜨릴 수 없습니다.

시크릿 소스는 [`test_aws_secrets.py`](test_aws_secrets.py)에 있습니다.
"""

import pathlib
import re

import pytest
from pydantic import ValidationError

from heymoa_ai.platform.config.settings import EnvSettings, LlmSettings, Settings

ENV_NAMES = {
    "APP_ENV",
    "DATABASE_URL",
    "DB_ECHO",
    "LLM_PROVIDER",
    "LLM_MODEL",
    "LLM_BASE_URL",
    "OPENAI_API_KEY",
    "EMBEDDING_MODEL",
    "LLM_REASONING_EFFORT",
    "LLM_CHAT_REASONING_EFFORT",
    "LOG_LEVEL",
    "LOG_DIR",
    "LANGFUSE_PUBLIC_KEY",
    "LANGFUSE_SECRET_KEY",
    "LANGFUSE_BASE_URL",
    "LANGFUSE_ENVIRONMENT",
    "HEYMOA_SERVER_BASE_URL",
    "INTERNAL_TOKEN",
    "CALLBACK_TIMEOUT_SECONDS",
    "ANALYSIS_WORKERS",
    "APPROVAL_TIMEOUT_SECONDS",
}
"""배포와 `.env.example`이 아는 이름 전부입니다. 여기서 빠지면 운영 설정이 조용히 무시됩니다."""


def _env_names(cls: type[EnvSettings]) -> set[str]:
    """이 설정과 그 안의 영역들이 실제로 읽는 환경변수 이름 전부입니다."""
    names: set[str] = set()
    for name, field in cls.model_fields.items():
        annotation = field.annotation
        if isinstance(annotation, type) and issubclass(annotation, EnvSettings):
            names |= _env_names(annotation)
        else:
            names.add(field.alias or name.upper())
    return names


DIRECT_ENV = {"AWS_REGION", "APP_SECRET_ID", "RDS_SECRET_ID", "DATABASE_URL_TEMPLATE"}
"""`Settings` 필드가 아니라 `aws_secrets.py`가 `os.environ`에서 직접 읽는 것들입니다.

설정 표에 안 나와서 빠뜨리기 쉽고, **빠졌을 때의 결과가 넷 다 다릅니다** — region은
기동을 죽이고, 앱 시크릿 ID는 기본값으로 돌고, RDS 둘은 DB URL을 로컬로 남깁니다.
그래서 예시 파일이 넷을 다 보여줘야 합니다.
"""


def test_env_example이_모든_키를_담는다() -> None:
    """운영자가 이 파일만 보고 설정을 다 알 수 있어야 합니다.

    빠진 키가 있으면 그 설정의 존재를 모릅니다 — 실제로 일곱이 빠져 있었습니다
    (PR #70 리뷰 1·4회차 P2).
    """
    example = (pathlib.Path(__file__).resolve().parents[2] / ".env.example").read_text()
    # **줄 통째로 봅니다.** `f"{name}=" in example`이면 `REGION`이 `AWS_REGION=`에
    # 걸려서 있는 것으로 판정됩니다 (PR #70 리뷰 6회차 P3).
    written = set(re.findall(r"^#?\s*([A-Z][A-Z0-9_]*)=", example, re.MULTILINE))

    assert (ENV_NAMES | DIRECT_ENV) - written == set()


def test_영역을_나눠도_환경변수_이름이_그대로다() -> None:
    """**이 분해가 깨뜨릴 수 있는 유일한 운영 계약입니다.**

    이름이 바뀌면 배포가 조용히 기본값으로 돕니다. 예외도 안 나고 로그도 안 남아서
    DB만 엉뚱한 곳을 보고 있게 됩니다.
    """
    assert _env_names(Settings) == ENV_NAMES


def test_영역이_각자_환경변수를_읽는다(
    monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path
) -> None:
    """중첩 모델이 아니라 영역마다 `BaseSettings`인 이유입니다.

    중첩이면 `DB__URL` 같은 이름을 요구해서 배포를 다 고쳐야 합니다.
    """
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://u:p@db:5432/other")

    assert Settings().database.url == "postgresql+psycopg://u:p@db:5432/other"


def test_소비자가_없는_설정은_기동을_막는다(
    monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path
) -> None:
    """0이면 요청은 202로 받아놓고 아무도 처리하지 않습니다. 종료도 못 합니다."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("ANALYSIS_WORKERS", "0")
    with pytest.raises(ValidationError):
        Settings()


def test_로그_레벨을_소문자로_줘도_받는다() -> None:
    """`setLevel`이 `Unknown level`로 터지면 로그 수준을 바꾸려다 기동이 죽습니다."""
    assert Settings(observability={"LOG_LEVEL": "debug"}).observability.log_level == "DEBUG"


def test_로그_레벨이_아니면_거절한다() -> None:
    with pytest.raises(ValidationError):
        Settings(observability={"LOG_LEVEL": "verbose"})


def test_채팅_강도를_비우면_분석_값을_따른다() -> None:
    """둘을 따로 두되 하나만 정하고 싶은 경우가 있습니다 (APP-236)."""
    settings = LlmSettings(LLM_REASONING_EFFORT="high", LLM_CHAT_REASONING_EFFORT=None)

    assert settings.chat_effort == "high"


def test_채팅_강도가_있으면_분석과_갈라진다() -> None:
    """**기다리는 사람이 다릅니다.** 분석은 배치라 품질이 우선이고 채팅은 사람이 기다립니다."""
    settings = LlmSettings(LLM_REASONING_EFFORT=None, LLM_CHAT_REASONING_EFFORT="low")

    assert (settings.reasoning_effort, settings.chat_effort) == (None, "low")
