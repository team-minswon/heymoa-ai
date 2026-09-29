import random
import statistics

import pytest

from tests.load.sessions import CLASSIFIER_DELAY, UTTERANCE_GAP, build_sessions


def test_발화_간격은_중앙값_4점6초_평균_8점8초를_따릅니다() -> None:
    rng = random.Random(7)
    gaps = [UTTERANCE_GAP.sample(rng) for _ in range(40_000)]

    # 꼬리가 두꺼워 평균은 표본 흔들림이 큽니다. 5% 안에서 봅니다.
    assert (statistics.median(gaps), statistics.fmean(gaps)) == pytest.approx((4.6, 8.8), rel=0.05)


def test_분류기_지연은_p50_4점4초_p95_5점9초를_따릅니다() -> None:
    rng = random.Random(7)
    delays = sorted(CLASSIFIER_DELAY.sample(rng) for _ in range(40_000))

    assert (delays[20_000], delays[38_000]) == pytest.approx((4.4, 5.9), rel=0.02)


def test_세션은_회의마다_실행_시간_안의_발화만_갖습니다() -> None:
    sessions = build_sessions(meetings=5, duration_seconds=120, seed=1)

    assert all(0 < offset <= 120 for session in sessions for offset in session.offsets)


def test_같은_씨앗이면_프로세스끼리_같은_회의를_봅니다() -> None:
    assert build_sessions(3, 60, seed=9) == build_sessions(3, 60, seed=9)


def test_끝나는_회의는_끝난_뒤_발화가_없습니다() -> None:
    sessions = build_sessions(meetings=40, duration_seconds=300, seed=1)
    ending = [session for session in sessions if session.ends_at is not None]

    assert ending and all(max(s.offsets, default=0) <= s.ends_at for s in ending)  # type: ignore[operator]
