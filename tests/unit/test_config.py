"""설정이 환경변수를 읽는가."""

import pathlib

import pytest

from heymoa_ai.infrastructure.config import DEFAULT_DATABASE_URL, Settings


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
