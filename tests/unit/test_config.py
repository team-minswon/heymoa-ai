"""설정이 환경변수를 읽는가."""

import pathlib

import pytest
from pydantic import ValidationError

from heymoa_ai.infrastructure import aws_secrets
from heymoa_ai.infrastructure.config import DEFAULT_DATABASE_URL, Settings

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


def test_환경변수가_없으면_로컬_기본값을_쓴다(
    monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path
) -> None:
    monkeypatch.chdir(tmp_path)  # 개발자 로컬 .env가 결과를 바꾸지 않게
    monkeypatch.delenv("DATABASE_URL", raising=False)
    assert Settings().database_url == DEFAULT_DATABASE_URL


def test_환경변수가_기본값을_덮는다(
    monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://u:p@db:5432/other")
    assert Settings().database_url == "postgresql+psycopg://u:p@db:5432/other"


@pytest.mark.parametrize("workers", ["0", "-1"])
def test_소비자가_없는_설정은_기동을_막는다(
    workers: str, monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path
) -> None:
    """0이면 요청은 202로 받아놓고 아무도 처리하지 않습니다. 종료도 못 합니다."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("ANALYSIS_WORKERS", workers)
    with pytest.raises(ValidationError):
        Settings()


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
    assert Settings().database_url == DEFAULT_DATABASE_URL


@pytest.mark.usefixtures("prod_env")
def test_prod는_시크릿에서_값을_읽는다() -> None:
    assert Settings().openai_api_key.get_secret_value() == "sk-from-secrets"


@pytest.mark.usefixtures("prod_env")
def test_비밀번호의_URL_특수문자를_인코딩한다() -> None:
    """`/`나 `@`를 그대로 끼우면 파서가 호스트 경계를 엉뚱한 곳에서 끊습니다."""
    url = Settings().database_url
    assert url == (
        "postgresql+psycopg://heymoa_admin:p%40ss%2Fword%231@db.example.com:5432/heymoa_ai"
    )


@pytest.mark.usefixtures("prod_env")
def test_시크릿의_빈_값은_기본값을_덮지_않는다() -> None:
    """자리만 만들어둔 키가 덮으면 Langfuse가 켜진 것처럼 보입니다."""
    assert Settings().langfuse_public_key.get_secret_value() == ""


def test_환경변수가_시크릿을_덮는다(monkeypatch: pytest.MonkeyPatch, prod_env: None) -> None:
    """시크릿에 잘못된 값이 들어갔을 때 재배포 없이 손쓸 자리입니다."""
    monkeypatch.setenv("OPENAI_API_KEY", "sk-override")
    assert Settings().openai_api_key.get_secret_value() == "sk-override"
