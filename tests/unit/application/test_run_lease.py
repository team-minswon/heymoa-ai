"""회의·프로젝트 분석 실행이 같이 쓰는 임대 규칙입니다."""

from datetime import UTC, datetime, timedelta

from heymoa.application.dto.run_lease import take_stale

NOW = datetime(2026, 9, 30, 10, tzinfo=UTC)


def test_임대가_남은_실행은_넘겨받지_않습니다() -> None:
    assert take_stale("run", True, NOW + timedelta(seconds=1), NOW, lambda: "taken") is None


def test_임대가_지난_실행은_넘겨받습니다() -> None:
    assert take_stale("run", True, NOW, NOW, lambda: "taken") == "taken"


def test_임대_시각이_없는_옛_실행은_끊긴_것으로_넘겨받습니다() -> None:
    assert take_stale("run", True, None, NOW, lambda: "taken") == "taken"


def test_실행_중이_아니면_그대로_돌려줍니다() -> None:
    assert take_stale("run", False, None, NOW, lambda: "taken") == "run"
