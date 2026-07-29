"""운영 시크릿을 언제 어떻게 읽는가.

`prod`에서만 붙는 소스라 로컬에서는 절대 안 타야 하고, 환경변수가 시크릿을 덮어야 합니다.
그 두 가지가 깨지면 운영에서 손쓸 자리가 사라집니다.
"""

import pathlib

import pytest

from heymoa_ai.platform.config import aws_secrets
from heymoa_ai.platform.config.settings import DEFAULT_DATABASE_URL, DatabaseSettings, Settings

APP_SECRET = {
    "OPENAI_API_KEY": "sk-from-secrets",
    "INTERNAL_TOKEN": "",
    "LANGFUSE_PUBLIC_KEY": "",
    "LANGFUSE_SECRET_KEY": "",
}
# RDS가 만드는 비밀번호에는 URL을 깨는 문자가 들어갈 수 있습니다.
RDS_SECRET = {"username": "heymoa_admin", "password": "p@ss/word#1"}


@pytest.fixture
def prod_env(monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("APP_ENV", "prod")
    monkeypatch.setenv("RDS_SECRET_ID", "rds!db-test")
    monkeypatch.setenv(
        "DATABASE_URL_TEMPLATE",
        "postgresql+psycopg://{user}:{password}@db.example.com:5432/heymoa_ai",
    )
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("DATABASE_URL", raising=False)

    def fake_load(secret_id: str) -> dict[str, str]:
        return RDS_SECRET if secret_id.startswith("rds!") else APP_SECRET

    monkeypatch.setattr(aws_secrets, "_load", fake_load)


def test_prod가_아니면_시크릿을_읽지_않는다(
    monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path
) -> None:
    """`local`·`dev`에서 AWS를 부르면 자격증명이 없어 기동 자체가 실패합니다."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("APP_ENV", "local")
    monkeypatch.delenv("DATABASE_URL", raising=False)

    def 부르면_실패(secret_id: str) -> dict[str, str]:
        raise AssertionError(f"local에서 시크릿을 읽었습니다: {secret_id}")

    monkeypatch.setattr(aws_secrets, "_load", 부르면_실패)
    assert DatabaseSettings().url == DEFAULT_DATABASE_URL


@pytest.mark.usefixtures("prod_env")
def test_prod는_시크릿에서_값을_읽는다() -> None:
    assert Settings().llm.api_key.get_secret_value() == "sk-from-secrets"


@pytest.mark.usefixtures("prod_env")
def test_비밀번호의_URL_특수문자를_인코딩한다() -> None:
    """`/`나 `@`를 그대로 끼우면 파서가 호스트 경계를 엉뚱한 곳에서 끊습니다."""
    assert Settings().database.url == (
        "postgresql+psycopg://heymoa_admin:p%40ss%2Fword%231@db.example.com:5432/heymoa_ai"
    )


@pytest.mark.usefixtures("prod_env")
def test_시크릿의_빈_값은_기본값을_덮지_않는다() -> None:
    """자리만 만들어둔 키가 덮으면 Langfuse가 켜진 것처럼 보입니다."""
    assert Settings().observability.langfuse_public_key.get_secret_value() == ""


@pytest.mark.usefixtures("prod_env")
def test_환경변수가_시크릿을_덮는다(monkeypatch: pytest.MonkeyPatch) -> None:
    """시크릿에 잘못된 값이 들어갔을 때 재배포 없이 손쓸 자리입니다."""
    monkeypatch.setenv("OPENAI_API_KEY", "sk-override")
    assert Settings().llm.api_key.get_secret_value() == "sk-override"


def test_같은_시크릿을_영역마다_다시_읽지_않는다(monkeypatch: pytest.MonkeyPatch) -> None:
    """설정이 영역별로 나뉘어 이 소스가 기동 한 번에 다섯 번 붙습니다.

    캐시가 없으면 같은 시크릿을 그 횟수만큼 읽어서 기동이 AWS 왕복에 묶입니다.
    """
    import boto3

    created: list[str] = []

    def fake_client(service: str, **kwargs: object) -> object:
        created.append(service)

        class _Stub:
            @staticmethod
            def get_secret_value(SecretId: str) -> dict[str, str]:  # noqa: N803 — boto3 시그니처입니다
                return {"SecretString": "{}"}

        return _Stub()

    monkeypatch.setattr(boto3, "client", fake_client)
    aws_secrets._load.cache_clear()  # noqa: SLF001 — 캐시 동작 자체가 검증 대상입니다

    for _ in range(5):
        aws_secrets._load("heymoa/ai/prod")  # noqa: SLF001

    assert created == ["secretsmanager"]


def test_시크릿_클라이언트가_AWS_REGION을_명시해서_만든다(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """**region이 없으면 boto3가 `NoRegionError`로 죽고 앱이 아예 안 뜹니다.**

    botocore는 region을 `AWS_DEFAULT_REGION`에서만 읽습니다 — `AWS_REGION`은 안 봅니다
    (`botocore 1.43.56`의 조회 순서를 확인했습니다). 그런데 운영 compose가 주는 것은
    `AWS_REGION` 쪽이라, 코드가 명시해 넘기지 않으면 기동·마이그레이션이 모두 실패합니다.
    """
    import boto3

    captured: dict[str, object] = {}

    def fake_client(service: str, **kwargs: object) -> object:
        captured["service"] = service
        captured.update(kwargs)

        class _Stub:
            @staticmethod
            def get_secret_value(SecretId: str) -> dict[str, str]:  # noqa: N803 — boto3 시그니처입니다
                return {"SecretString": "{}"}

        return _Stub()

    monkeypatch.setattr(boto3, "client", fake_client)
    monkeypatch.setenv("AWS_REGION", "ap-northeast-2")
    monkeypatch.delenv("AWS_DEFAULT_REGION", raising=False)

    aws_secrets._load.cache_clear()  # noqa: SLF001 — 캐시가 살아 있으면 클라이언트를 안 만듭니다
    aws_secrets._load("heymoa/ai/prod")  # noqa: SLF001 — 이 함수가 클라이언트를 만드는 자리입니다

    assert captured["region_name"] == "ap-northeast-2"
