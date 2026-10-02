"""`config/settings.py`가 **우리 규칙**대로 읽는가.

pydantic 자체 동작(기본값이 있다·타입을 강제한다·환경변수가 기본값을 덮는다)은 검증하지
않습니다. 그건 라이브러리가 보장하고 우리가 깨뜨릴 수 없습니다.
"""

import re
from pathlib import Path

import pytest
from pydantic import ValidationError

from benchmarks.settings import BenchmarkEnv
from heymoa.infrastructure.config.settings import (
    EnvSettings,
    LlmSettings,
    ObservabilitySettings,
    RuntimeSettings,
    ServerSettings,
)
from tests.paths import ROOT

AREAS = (
    "heymoa.infrastructure.config.settings.DatabaseSettings",
    "heymoa.infrastructure.config.settings.LlmSettings",
    "heymoa.infrastructure.config.settings.ServerSettings",
    "heymoa.infrastructure.config.settings.RuntimeSettings",
    "heymoa.infrastructure.config.settings.ObservabilitySettings",
    "heymoa.infrastructure.config.settings.StreamSettings",
)

ENV_NAMES = {
    "DATABASE_URL",
    "DB_ECHO",
    "DB_POOL_TIMEOUT_SECONDS",
    "DB_CHECKPOINT_POOL_TIMEOUT_SECONDS",
    "DB_CHECKPOINT_KEEPALIVES",
    "DB_CHECKPOINT_KEEPALIVES_IDLE_SECONDS",
    "DB_CHECKPOINT_KEEPALIVES_INTERVAL_SECONDS",
    "DB_CHECKPOINT_KEEPALIVES_COUNT",
    "DB_CHECKPOINT_TCP_USER_TIMEOUT_MS",
    "LLM_API_KEY",
    "GATEWAY_BASE_URL",
    "SERVER_BASE_URL",
    "INTERNAL_API_TOKEN",
    "SERVER_TIMEOUT_SECONDS",
    "TRUSTED_CALLBACK_ORIGINS",
    "EXTERNAL_WRITES_ENABLED",
    "LIVE_CONTEXT_ENABLED",
    "LIVE_RELATIONS_ENABLED",
    "RELATION_LEDGER",
    "MEETING_SUMMARY_RELATIONS_ENABLED",
    "POLICY_MANIFEST_PATH",
    "SQS_CONSUMER_ENABLED",
    "SQS_QUEUE_NAME",
    "ANALYSIS_CONSUMER_ENABLED",
    "ANALYSIS_QUEUE_NAME",
    "PROJECT_CONSUMER_ENABLED",
    "PROJECT_QUEUE_NAME",
    "ANALYSIS_WORKERS",
    "LOG_LEVEL",
    "LOG_DIR",
    "LANGFUSE_PUBLIC_KEY",
    "LANGFUSE_SECRET_KEY",
    "LANGFUSE_BASE_URL",
    "LANGFUSE_ENVIRONMENT",
    "VALKEY_URL",
    "VALKEY_PASSWORD",
    "TURN_STREAM_TTL_SECONDS",
    "TURN_STREAM_MAXLEN",
    "VALKEY_SOCKET_TIMEOUT_SECONDS",
    "VALKEY_CONNECT_TIMEOUT_SECONDS",
    "VALKEY_HEALTH_CHECK_SECONDS",
}
"""배포와 `.env.example`이 아는 이름 전부입니다. 여기서 빠지면 운영 설정이 조용히 무시됩니다."""

DIRECT_ENV = {"APP_ENV", "AWS_REGION", "APP_SECRET_ID", "RDS_SECRET_ID", "DATABASE_URL_TEMPLATE"}
"""설정 필드가 아니라 `os.environ`에서 직접 읽는 것들입니다.

설정 표에 안 나와서 빠뜨리기 쉽고, **빠졌을 때의 결과가 다 다릅니다** — region은 기동을
죽이고, 앱 시크릿 ID는 기본값으로 돌고, RDS 둘은 DB URL을 로컬로 남깁니다.
그래서 예시 파일이 전부 보여줘야 합니다.
"""

HARNESS_ENV = {"LINEAR_API_KEY", "TEST_DATABASE_URL"}
"""서비스가 아니라 하네스와 테스트가 읽습니다. 예시 파일에는 있어야 합니다."""

BENCHMARK_ENV = {
    f"{BenchmarkEnv.model_config.get('env_prefix', '')}{name}".upper()
    for name in BenchmarkEnv.model_fields
}
"""서비스가 아니라 벤치마크가 읽습니다. 필드에서 이름을 뽑아 필드를 지우면 예시 파일에도 남지 않습니다."""


def _env_names() -> set[str]:
    """영역들이 실제로 읽는 환경변수 이름 전부입니다."""
    return {
        field.alias or name.upper()
        for area in _areas()
        for name, field in area.model_fields.items()
    }


def _areas() -> list[type[EnvSettings]]:
    return [
        cls
        for cls in EnvSettings.__subclasses__()
        if f"{cls.__module__}.{cls.__qualname__}" in AREAS
    ]


def test_영역이_여섯_다_잡힌다() -> None:
    """이름을 문자열로 적어서 영역이 늘거나 이름이 바뀌면 아래 대조가 조용히 헐거워집니다."""
    assert len(_areas()) == len(AREAS)


def test_읽는_이름이_배포가_아는_이름과_같다() -> None:
    """**이 분해가 깨뜨릴 수 있는 유일한 운영 계약입니다.**

    이름이 바뀌면 배포가 조용히 기본값으로 돕니다. 예외도 안 나고 로그도 안 남아서
    DB만 엉뚱한 곳을 보고 있게 됩니다. 실제로 APP-298에서 넷이 어긋났습니다.
    """
    assert _env_names() == ENV_NAMES


def test_env_example이_모든_키를_담는다() -> None:
    """운영자가 이 파일만 보고 설정을 다 알 수 있어야 합니다.

    빠진 키가 있으면 그 설정의 존재를 모릅니다.
    """
    example = (ROOT / ".env.example").read_text()
    # **줄 통째로 봅니다.** `f"{name}=" in example`이면 `REGION`이 `AWS_REGION=`에
    # 걸려서 있는 것으로 판정됩니다.
    written = set(re.findall(r"^#?\s*([A-Z][A-Z0-9_]*)=", example, re.MULTILINE))

    assert (ENV_NAMES | DIRECT_ENV | HARNESS_ENV | BENCHMARK_ENV) - written == set()


def test_env_example에_안_읽는_키가_없다() -> None:
    """남아 있으면 운영자가 채워 넣고 왜 안 먹는지를 찾습니다."""
    example = (ROOT / ".env.example").read_text()
    written = set(re.findall(r"^#?\s*([A-Z][A-Z0-9_]*)=", example, re.MULTILINE))

    assert written - (ENV_NAMES | DIRECT_ENV | HARNESS_ENV | BENCHMARK_ENV) == set()


def test_로그_레벨이_아니면_거절한다() -> None:
    with pytest.raises(ValidationError):
        ObservabilitySettings(LOG_LEVEL="verbose")


def test_langfuse는_키가_둘_다_있어야_켜진다() -> None:
    """하나만 있으면 Langfuse가 조용히 버립니다. 켜진 줄 알고 trace를 찾게 됩니다."""
    assert not ObservabilitySettings(LANGFUSE_PUBLIC_KEY="pk-lf-x").tracing_enabled


def test_callback_출처를_비우면_server_주소만_믿는다() -> None:
    """기본값이 "아무나"가 되면 안 됩니다."""
    settings = ServerSettings(SERVER_BASE_URL="http://server:8080", TRUSTED_CALLBACK_ORIGINS="")

    assert settings.callback_origins == ("http://server:8080",)


def test_callback_출처를_쉼표로_나눈다() -> None:
    settings = ServerSettings(TRUSTED_CALLBACK_ORIGINS=" http://a:1 , http://b:2 ")

    assert settings.callback_origins == ("http://a:1", "http://b:2")


def test_모델_이름은_설정이_아니다() -> None:
    """모델·추론 강도는 `profiles.yml`이 갖습니다. 여기 있는 것은 접속 정보뿐입니다.

    환경변수로 두면 역할마다 다른 모델을 쓸 수가 없습니다.
    """
    assert not {"LLM_MODEL", "LLM_PROVIDER", "LLM_REASONING_EFFORT"} & {
        field.alias or name for name, field in LlmSettings.model_fields.items()
    }


@pytest.mark.parametrize("given", ["debug", " Debug ", "DEBUG"])
def test_로그_레벨의_공백과_대소문자를_털어낸다(given: str) -> None:
    """`.env`와 compose에 공백이 딸려 옵니다. 그것을 오타로 셀 이유가 없습니다.

    `setLevel`이 `Unknown level`로 터지면 로그 수준을 바꾸려다 기동이 죽습니다.
    """
    assert ObservabilitySettings(LOG_LEVEL=given).log_level == "DEBUG"


LEAK = "s3cr3t-do-not-log"  # noqa: S105 — 시크릿이 아니라 로그에 나오면 안 되는 표식입니다


def test_내부_토큰은_찍어도_안_샌다() -> None:
    """`SecretStr`이 아니면 설정을 로그에 한 번 찍는 것으로 끝납니다."""
    settings = ServerSettings(INTERNAL_API_TOKEN=LEAK)

    assert LEAK not in repr(settings)


def test_실시간_context는_server_계약을_pin하기_전까지_기본으로_꺼져_있다() -> None:
    assert RuntimeSettings().live_context_enabled is False


def test_실시간_관계는_기본으로_켜져_있다() -> None:
    """관계 흐름은 분류 cycle 밖에서 돌아, 켠 채 문제를 고칩니다."""
    assert RuntimeSettings().live_relations_enabled is True


def test_요약의_관계_해석은_기본으로_꺼져_있다() -> None:
    """켜고 끈 요약 품질에 차이가 없어(APP-603 spec) 호출 입력이 작은 쪽이 기본입니다."""
    assert RuntimeSettings().meeting_summary_relations_enabled is False


def test_정책_manifest_경로는_기본으로_비어_있다() -> None:
    """비면 이미지에 담긴 정책으로 돕니다. 배포가 그것을 덮을 때만 씁니다."""
    assert RuntimeSettings().policy_manifest_path is None


def test_정책_manifest_경로를_환경변수로_받는다() -> None:
    """짝 검사가 시험용 정책을 이 통로로 밀어 넣습니다."""
    settings = RuntimeSettings(POLICY_MANIFEST_PATH="/etc/heymoa/pair.yml")

    assert settings.policy_manifest_path == Path("/etc/heymoa/pair.yml")


def test_빈_manifest_경로는_안_준_것으로_본다() -> None:
    """**빈 문자열은 `Path(".")` 이 되어 기동이 "디렉터리입니다"로 죽습니다.**
    compose 나 배포가 값을 지울 때 이름을 지우지 않고 비우는 일이 흔합니다."""
    assert RuntimeSettings(POLICY_MANIFEST_PATH="  ").policy_manifest_path is None


@pytest.mark.parametrize("workers", [0, -1])
def test_분석_일꾼_수는_1_미만이면_받지_않는다(workers: int) -> None:
    """0 이면 분석이 아무도 안 돌고, 소비자의 기동 루프만 헛돕니다."""
    with pytest.raises(ValidationError):
        RuntimeSettings(ANALYSIS_WORKERS=workers)


def test_분석_일꾼_수의_기본은_둘이다() -> None:
    assert RuntimeSettings().analysis_workers == 2
