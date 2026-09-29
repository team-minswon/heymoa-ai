"""부하 실험의 합성 회의와 대역 지연 분포입니다.

프로세스끼리 같은 회의를 봐야 advisory lock 을 다툽니다. 그래서 회의는 씨앗 하나에서
결정적으로 만들고, 실행기가 파일로 내려 자식 프로세스가 같은 것을 읽습니다.
"""

import math
import random
from dataclasses import dataclass

from heymoa.application.identifiers.tsid import Tsid

__all__ = [
    "CLASSIFIER_DELAY",
    "EMBEDDING_DELAY_SECONDS",
    "JUDGE_DELAY_SECONDS",
    "RELATION_DELAY",
    "UTTERANCE_GAP",
    "ENDING_SHARE",
    "LEDGER_DELAY_SECONDS",
    "LogNormal",
    "Session",
    "build_sessions",
]


@dataclass(frozen=True, slots=True)
class LogNormal:
    """로그정규 분포 하나입니다. 중앙값이 `exp(mu)` 입니다."""

    mu: float
    sigma: float

    @classmethod
    def from_median_mean(cls, median: float, mean: float) -> "LogNormal":
        """평균 = 중앙값 × exp(σ²/2) 에서 σ 를 되짚습니다."""
        return cls(math.log(median), math.sqrt(2 * math.log(mean / median)))

    def sample(self, rng: random.Random) -> float:
        return rng.lognormvariate(self.mu, self.sigma)


UTTERANCE_GAP = LogNormal.from_median_mean(4.6, 8.8)
"""실제 회의의 발화 간격(초)입니다. 중앙값 4.6·평균 8.8 은 조사에서 잰 값입니다."""

CLASSIFIER_DELAY = LogNormal(math.log(4.4), 0.18)
"""가짜 분류기의 모델 호출 지연(초)입니다. p50 4.4·p95 5.9 가 되는 σ 입니다."""

JUDGE_DELAY_SECONDS = 0.3
RELATION_DELAY = LogNormal(math.log(0.3), 0.3)
"""관계 판정(Jev) 한 호출의 지연(초)입니다. 도착 명제마다 한 호출이라 cycle 안에서 이어 붙습니다."""
LEDGER_DELAY_SECONDS = 0.02
"""관계 이력 HTTP 한 왕복의 지연(초)입니다."""

ENDING_SHARE = 0.3
"""실행 중에 끝나는 회의의 몫입니다. 끝나는 회의가 종료 경로와 색인 작업의 관계 따라잡기를 돌립니다."""
EMBEDDING_DELAY_SECONDS = 0.1


@dataclass(frozen=True, slots=True)
class Session:
    """회의 하나입니다. `offsets` 는 실행 시작 기준 발화 확정 시각(초)입니다.

    `ends_at` 이 있으면 그 시각(초)에 회의가 끝나고, 그 뒤로는 발화가 없습니다.
    """

    note_id: Tsid
    offsets: tuple[float, ...]
    ends_at: float | None = None


def build_sessions(meetings: int, duration_seconds: float, seed: int) -> list[Session]:
    """실행 시간 동안 이어지는 회의 `meetings` 개를 만듭니다. `ENDING_SHARE` 만큼은 도중에 끝납니다."""
    rng = random.Random(seed)
    sessions = []
    for _ in range(meetings):
        # 아래 16비트는 서버 자리가 발화 번호로 씁니다(`server._Meeting`).
        note_id = Tsid(rng.getrandbits(40))
        ends_at = rng.uniform(0.4, 0.8) * duration_seconds if rng.random() < ENDING_SHARE else None
        last = duration_seconds if ends_at is None else ends_at
        offsets: list[float] = []
        at = UTTERANCE_GAP.sample(rng)
        while at <= last:
            offsets.append(at)
            at += UTTERANCE_GAP.sample(rng)
        sessions.append(Session(note_id, tuple(offsets), ends_at))
    return sessions
