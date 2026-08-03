"""측정 스크립트가 표를 만들기 전에 무엇을 버리고 무엇을 견디나 (APP-319).

스크립트 자체는 실제 모델을 불러서 돌릴 수 없습니다(과금). 그래서 **모으는 부분만**
순수 함수로 떼어 봅니다. LLM에 닿는 자리는 `_turn` 하나이고 그것만 대역으로 바꿉니다.

여기서 지키는 것 둘입니다. 캐시가 이미 데워진 회차를 cold라고 적으면 표가 캐시 이득을
축의 효과로 읽습니다. 그리고 한 칸이 터졌다고 남은 칸을 안 돌면, 되돌려 받는 것이
표가 아니라 스택 트레이스 하나입니다.
"""

import logging
from collections.abc import Iterator

import pytest
from scripts.measure_chat_latency import (
    METRIC_LOGGER,
    Cell,
    _cold,
    _collect,
    _rounds,
    _Rows,
    _stat,
    _table,
)

from heymoa.application.policies.nodes import Effort

WORKSPACE = "0WS0000000001"


def _row(first_token_ms: int, cache_read: int, cold: str) -> dict[str, str]:
    return {
        "first_token_ms": str(first_token_ms),
        "cache_read_tokens": str(cache_read),
        "cold": cold,
    }


def _cell(*rows: dict[str, str]) -> Cell:
    return Cell("effort", "minimal", rows=list(rows))


def test_캐시에서_읽은_것이_있으면_warm이다() -> None:
    """**회차 번호로 정하지 않습니다.** 축이 같은 노트를 쓰면 둘째 칸의 첫 회차는 이미 데워져 있습니다."""
    assert _cold(_row(3000, 1200, "")) == "아니오"


def test_캐시에서_한_토큰도_안_읽었으면_cold다() -> None:
    assert _cold(_row(8000, 0, "")) == "예"


def test_프리필_정보가_없는_행도_가른다() -> None:
    """provider가 토큰 정보를 안 주는 턴이 있습니다. 없다고 그 행을 잃으면 안 됩니다."""
    assert _cold({"first_token_ms": "8000"}) == "예"


def test_캐시_토큰이_수로_안_읽히면_cold로_본다() -> None:
    """읽어낸 캐시 토큰이 없다는 것까지가 아는 전부입니다. warm이라고 적을 근거가 없습니다."""
    assert _cold({"first_token_ms": "8000", "cache_read_tokens": "없음"}) == "예"


def test_cold와_warm을_다른_행으로_적는다() -> None:
    """한 칸에 뭉개면 표가 캐시 이득을 축의 효과로 읽습니다."""
    table = _table([_cell(_row(8000, 0, "예"), _row(3000, 1200, "아니오"))])

    assert table.count("| effort | minimal |") == 2


def test_통계는_중앙값과_최소_최대로_낸다() -> None:
    """평균은 캐시가 갈린 회차를 한 칸에 뭉갭니다."""
    rows = [_row(100, 0, "예"), _row(300, 0, "예"), _row(1100, 0, "예")]

    assert _stat(rows, "first_token_ms") == "300 (100~1100)"


def test_값이_하나도_없는_칸은_통계를_비운다() -> None:
    """0으로 적으면 "즉시 답한 칸"으로 읽힙니다."""
    assert _stat([], "first_token_ms") == "—"


def test_첫_토큰이_없는_행은_통계에서_뺀다() -> None:
    """지표가 `first_token_ms=없음`을 냅니다. 이걸 0으로 세면 중앙값이 통째로 내려갑니다."""
    rows = [_row(100, 0, "예"), {"first_token_ms": "없음", "cold": "예"}, _row(300, 0, "예")]

    assert _stat(rows, "first_token_ms") == "200 (100~300)"


def test_전부_실패한_표도_행을_낸다() -> None:
    """칸이 통째로 비면 안 돌린 것인지 다 터진 것인지 표에서 안 갈립니다."""
    cells = [Cell("effort", "minimal", error="boom"), Cell("model", "gpt-5", error="boom")]

    assert _table(cells).count("| — | 0 |") == 2


def test_행을_남긴_칸은_터졌어도_통계를_낸다() -> None:
    """회차 하나가 터졌다고 앞서 모은 회차를 버리면 그 칸을 다시 처음부터 돌려야 합니다."""
    cell = _cell(_row(8000, 0, "예"))
    cell.error = "boom"

    assert "| effort | minimal | 예 | 1 |" in _table([cell])


def _order(*rounds: int) -> list[str]:
    cells = [Cell("axis", label, rounds=count) for label, count in zip("가나", rounds, strict=True)]
    return [cell.label for _, cell in _rounds(cells)]


def test_회차를_칸끼리_섞어서_돈다() -> None:
    """한 칸을 몰아 돌리면 나중에 도는 칸이 캐시 덕을 보고, 표는 그것을 축의 효과로 적습니다."""
    assert _order(2, 2) == ["가", "나", "가", "나"]


def test_회차가_적은_칸은_먼저_끝난다() -> None:
    """축마다 회차가 다릅니다. 짧은 칸을 회차 수만큼만 돌아야 합니다."""
    assert _order(1, 3) == ["가", "나", "나", "나"]


@pytest.fixture
def rows() -> Iterator[_Rows]:
    """지표 로거에 붙였다 뗍니다. 스크립트가 프로덕션에서 하는 것과 같은 배선입니다."""
    handler = _Rows()
    logger = logging.getLogger(METRIC_LOGGER)
    level = logger.level
    logger.addHandler(handler)
    logger.setLevel(logging.INFO)
    yield handler
    logger.removeHandler(handler)
    logger.setLevel(level)


def _emit(first_token_ms: int, cache_read: int) -> None:
    logging.getLogger(METRIC_LOGGER).info(
        "실행 지표: feature=chat first_token_ms=%d cache_read_tokens=%d outcome=ok",
        first_token_ms,
        cache_read,
    )


async def test_한_칸이_터져도_남은_칸은_계속_돈다(
    rows: _Rows, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`minimal`을 안 받는 조합이 있습니다. 거기서 멈추면 나머지 축을 다시 처음부터 돌려야 합니다."""
    minimal = Cell("effort", "minimal", effort=Effort.MINIMAL, rounds=2)
    low = Cell("effort", "low", effort=Effort.LOW, rounds=2)

    async def turn(cell: Cell, workspace_id: str) -> None:
        if cell.effort is Effort.MINIMAL:
            raise RuntimeError("UnsupportedParamsError: minimal은 이 모델이 안 받습니다")
        _emit(8000, 0)

    monkeypatch.setattr("scripts.measure_chat_latency._turn", turn)

    await _collect([minimal, low], WORKSPACE, rows)

    assert len(low.rows) == 2


async def test_터진_칸은_실패_사유를_들고_있다(
    rows: _Rows, monkeypatch: pytest.MonkeyPatch
) -> None:
    """사유가 없으면 그 칸이 빈 것이 실패 때문인지 안 돌린 것인지 표에서 안 갈립니다."""
    minimal = Cell("effort", "minimal", effort=Effort.MINIMAL, rounds=1)

    async def turn(cell: Cell, workspace_id: str) -> None:
        raise RuntimeError("UnsupportedParamsError: minimal은 이 모델이 안 받습니다")

    monkeypatch.setattr("scripts.measure_chat_latency._turn", turn)

    await _collect([minimal], WORKSPACE, rows)

    assert "UnsupportedParamsError" in minimal.error


async def test_한_회차가_터져도_그_칸의_남은_회차는_돈다(
    rows: _Rows, monkeypatch: pytest.MonkeyPatch
) -> None:
    """터진 칸을 통째로 접으면, 간헐적으로 실패하는 축은 표에서 영영 빈칸으로 남습니다."""
    cell = Cell("effort", "minimal", effort=Effort.MINIMAL, rounds=3)
    attempts = iter((True, False, False))

    async def turn(target: Cell, workspace_id: str) -> None:
        if next(attempts):
            raise RuntimeError("첫 회차만 터집니다")
        _emit(8000, 0)

    monkeypatch.setattr("scripts.measure_chat_latency._turn", turn)

    await _collect([cell], WORKSPACE, rows)

    assert len(cell.rows) == 2


async def test_터진_회차가_남긴_행은_다음_회차에_안_붙는다(
    rows: _Rows, monkeypatch: pytest.MonkeyPatch
) -> None:
    """지표는 `finally`에서 나가서 턴이 터져도 한 줄이 남습니다. 그 줄을 다음 회차 것으로 세면 회차 수가 틀립니다."""
    cell = Cell("effort", "low", effort=Effort.LOW, rounds=2)
    attempts = iter((True, False))

    async def turn(target: Cell, workspace_id: str) -> None:
        _emit(9999, 0)
        if next(attempts):
            raise RuntimeError("지표를 내고 나서 터집니다")

    monkeypatch.setattr("scripts.measure_chat_latency._turn", turn)

    await _collect([cell], WORKSPACE, rows)

    assert len(cell.rows) == 1


def test_값에_등호가_들어_있어도_통째로_받는다(rows: _Rows) -> None:
    """`=`로 한 번만 자릅니다. 두 번 자르면 run_key가 앞토막만 남아 trace를 못 찾습니다."""
    logging.getLogger(METRIC_LOGGER).info("실행 지표: run_key=a=b first_token_ms=100")

    assert rows.rows[0]["run_key"] == "a=b"


def test_지표가_아닌_줄은_안_받는다(rows: _Rows) -> None:
    """같은 로거에 다른 줄이 섞이면 표가 있지도 않은 회차를 셉니다."""
    logging.getLogger(METRIC_LOGGER).info("실행 지표를 남기지 못했습니다: boom")

    assert rows.rows == []


async def test_모은_행마다_캐시_상태가_붙는다(rows: _Rows, monkeypatch: pytest.MonkeyPatch) -> None:
    """캐시가 데워진 회차와 아닌 회차를 같은 칸에 뭉개면 표가 거짓말을 합니다."""
    cell = Cell("effort", "low", effort=Effort.LOW, rounds=2)
    reads = iter((0, 1200))

    async def turn(target: Cell, workspace_id: str) -> None:
        _emit(8000, next(reads))

    monkeypatch.setattr("scripts.measure_chat_latency._turn", turn)

    await _collect([cell], WORKSPACE, rows)

    assert [row["cold"] for row in cell.rows] == ["예", "아니오"]
