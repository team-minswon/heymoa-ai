"""yml 대체 경고는 사유가 바뀔 때만 남는가. DB 장애 동안 호출마다 남으면 로그와 경보가 넘칩니다."""

import logging

import pytest

from heymoa.infrastructure.observability.model.prompts import PromptSourceKind, PromptSourceObserver

NAME = "chat/note"


def _warnings(caplog: pytest.LogCaptureFixture) -> int:
    return sum(record.levelno == logging.WARNING for record in caplog.records)


def test_같은_사유가_이어지면_경고는_한_번이다(caplog: pytest.LogCaptureFixture) -> None:
    observer = PromptSourceObserver()
    for _ in range(3):
        observer.report_yml_fallback(NAME, "StorageUnavailableError")
    assert _warnings(caplog) == 1


def test_회복한_뒤_다시_실패하면_다시_경고한다(caplog: pytest.LogCaptureFixture) -> None:
    observer = PromptSourceObserver()
    observer.report_yml_fallback(NAME, "StorageUnavailableError")
    observer.report_source(NAME, PromptSourceKind.DB)
    observer.report_yml_fallback(NAME, "StorageUnavailableError")
    assert _warnings(caplog) == 2
