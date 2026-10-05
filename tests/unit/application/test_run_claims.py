"""`renewing_lease` — 담당 기한을 주기마다 늘리는 루프의 실패 갈래입니다.

잠과 시계를 주입해 실제 시간을 쓰지 않습니다. 블록은 갱신이 원하는 횟수만큼 불린 뒤에 나갑니다.
"""

import asyncio
from collections.abc import Callable
from itertools import chain, repeat

import pytest

from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.policies.runtime import LeaseRenewalPolicy
from heymoa.application.services.run_claims import (
    LeaseUnconfirmedError,
    RenewalOutcome,
    renewing_lease,
)

POLICY = LeaseRenewalPolicy(ttl_seconds=0.4, every_seconds=0.1)
"""연속 실패 허용은 round(0.4 / 0.1) − 1 = 3 입니다."""


class ConflictError(ValueError):
    """소유권 충돌입니다. 그 밖의 `ValueError` 와 갈라 보는 것이 이 시험의 핵심입니다."""


class Renew:
    """호출마다 `script` 의 다음 항목을 올리고(None 은 성공), 다 쓰면 성공합니다. `wanted` 번 불리면 끝입니다."""

    def __init__(self, *script: Exception | None, wanted: int) -> None:
        self.script = list(script)
        self.wanted = wanted
        self.calls = 0
        self.done = asyncio.Event()

    async def __call__(self) -> None:
        self.calls += 1
        if self.calls > self.wanted:
            await asyncio.Event().wait()  # 블록이 나가며 거둡니다
        if self.calls >= self.wanted:
            self.done.set()
        error = self.script.pop(0) if self.script else None
        if error is not None:
            raise error


async def _yield(_seconds: float) -> None:
    await asyncio.sleep(0)


async def _renewing(
    renew: Renew,
    *,
    report: Callable[[RenewalOutcome, float | None], None] | None = None,
    monotonic: Callable[[], float] = lambda: 0.0,
) -> None:
    async with renewing_lease(
        renew,
        POLICY,
        Tsid(1),
        conflict=ConflictError,
        report=report,
        sleep=_yield,
        monotonic=monotonic,
    ):
        await renew.done.wait()
        # 쓰기는 따로 띄운 태스크라, 마지막 결과가 보고될 때까지 한두 번 양보합니다.
        for _ in range(3):
            await asyncio.sleep(0)


async def test_관측_콜백이_예외를_던져도_갱신은_이어집니다() -> None:
    renew = Renew(wanted=3)

    def report(_outcome: RenewalOutcome, _interval: float | None) -> None:
        raise RuntimeError("지표 내보내기 실패")

    await _renewing(renew, report=report)

    assert renew.calls >= 3


async def test_소유권_충돌이_아닌_ValueError_는_실패로_세고_다음_주기에_다시_갑니다() -> None:
    """보관소 손상처럼 규칙 밖에서 난 `ValueError` 를 소유권 상실로 읽으면 살아 있는 실행을 버립니다."""
    outcomes: list[RenewalOutcome] = []

    await _renewing(
        Renew(ValueError("행이 깨졌습니다"), wanted=2),
        report=lambda outcome, _interval: outcomes.append(outcome),
    )

    assert outcomes == ["failed", "renewed"]


async def test_갱신이_한_번_성공하면_연속_실패_횟수가_처음으로_돌아갑니다() -> None:
    """누적으로 세면 띄엄띄엄 난 쓰기 오류가 허용(3)에 닿아 멀쩡한 실행을 멈춥니다."""
    outcomes: list[RenewalOutcome] = []

    await _renewing(
        Renew(OSError(), OSError(), None, OSError(), OSError(), wanted=6),
        report=lambda outcome, _interval: outcomes.append(outcome),
    )

    assert outcomes == ["failed", "failed", "renewed", "failed", "failed", "renewed"]


async def test_늘린_간격은_앞_성공_뒤_지난_시간입니다() -> None:
    """임대 여유(TTL − 간격)를 이 값으로 읽습니다. 시작 기준으로 재면 갈수록 여유가 없어 보입니다."""
    # 시작 · (주기마다) 잠 계산 → 쓰기 시작 순으로 읽습니다. 간격은 쓰기 시작 시각끼리의 차입니다.
    clock = chain([0.0, 0.0, 15.0, 15.0, 31.0], repeat(31.0))
    intervals: list[float | None] = []

    await _renewing(
        Renew(wanted=2),
        report=lambda _outcome, interval: intervals.append(interval),
        monotonic=lambda: next(clock),
    )

    assert intervals == [15.0, 16.0]


async def test_갱신_쓰기가_반환하지_않아도_확인_시한에_멈춥니다() -> None:
    """잠금 대기에 매달린 쓰기는 예외를 안 올립니다. 반환 뒤에만 시간을 보면 임대가 끝나도 생성이 돕니다."""
    outcomes: list[RenewalOutcome] = []

    async def hang() -> None:
        await asyncio.Event().wait()

    clock = chain([0.0, 0.0], repeat(POLICY.unconfirmed_after_seconds))
    with pytest.raises(LeaseUnconfirmedError):
        async with renewing_lease(
            hang,
            POLICY,
            Tsid(1),
            conflict=ConflictError,
            report=lambda outcome, _interval: outcomes.append(outcome),
            sleep=_yield,
            monotonic=lambda: next(clock),
        ):
            await asyncio.Event().wait()

    assert outcomes == ["timed_out", "unconfirmed"]


async def test_블록이_끝나면_대기_중인_갱신_쓰기도_취소합니다() -> None:
    """남겨 두면 담당을 놓은 뒤 늦은 갱신이 임대를 되살려 다음 수신이 busy 로 끝납니다."""
    cancelled = asyncio.Event()

    async def hang() -> None:
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            cancelled.set()
            raise

    with pytest.raises(RuntimeError, match="생성 실패"):
        async with renewing_lease(hang, POLICY, Tsid(1), conflict=ConflictError, sleep=_yield):
            await asyncio.sleep(0.01)
            raise RuntimeError("생성 실패")

    await asyncio.wait_for(cancelled.wait(), 1)


async def test_첫_확인_예산은_claim_시작_시각부터입니다() -> None:
    """claim 이 잠금을 기다린 만큼 임대는 이미 흘렀습니다. 루프 시작 시각으로 재면 그만큼 늦게 멈춥니다."""
    outcomes: list[RenewalOutcome] = []
    clock = repeat(POLICY.unconfirmed_after_seconds + 0.05)

    async def hang() -> None:
        await asyncio.Event().wait()

    with pytest.raises(LeaseUnconfirmedError):
        async with renewing_lease(
            hang,
            POLICY,
            Tsid(1),
            conflict=ConflictError,
            claimed_at=0.0,
            report=lambda outcome, _interval: outcomes.append(outcome),
            sleep=_yield,
            monotonic=lambda: next(clock),
        ):
            await asyncio.Event().wait()

    assert outcomes == ["timed_out", "unconfirmed"]


async def test_늦게_실패한_뒤의_잠은_남은_확인_예산을_넘지_않습니다() -> None:
    """한 주기를 다 자면 시한(0.3초)을 지나서야 멈춥니다. 남은 예산(0.05초)만 잡니다."""
    slept: list[float] = []

    async def sleep(seconds: float) -> None:
        slept.append(seconds)
        await asyncio.sleep(0)

    # 시작 · 잠 계산 · 쓰기 시작 · 실패 뒤 경과 · 잠 계산 · 쓰기 시작 · 실패 뒤 경과
    clock = chain([0.0, 0.0, 0.0, 0.25, 0.25, 0.35, 0.35], repeat(0.35))
    with pytest.raises(LeaseUnconfirmedError):
        async with renewing_lease(
            Renew(OSError(), OSError(), OSError(), wanted=99),
            POLICY,
            Tsid(1),
            conflict=ConflictError,
            sleep=sleep,
            monotonic=lambda: next(clock),
        ):
            await asyncio.Event().wait()

    assert slept == [pytest.approx(0.1), pytest.approx(0.05)]
