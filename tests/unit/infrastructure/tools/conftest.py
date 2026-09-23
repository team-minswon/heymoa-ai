"""외부 쓰기의 요청 조립을 검증하는 도구 테스트 설정입니다."""

import pytest


@pytest.fixture(autouse=True)
def _enable_external_writes_in_tool_tests(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("EXTERNAL_WRITES_ENABLED", "true")
