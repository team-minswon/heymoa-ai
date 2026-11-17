"""회차 결과를 케이스별 판정과 다수결로 접습니다. 모델을 부르지 않습니다.

한 케이스는 발화 하나이고, 그 발화를 덮은 주기의 결과로 판정합니다. 양성(취소 발화)은
`RETRACT` 가 라벨이 가리킨 대상을 닫았는가, 음성은 `RETRACT` 가 하나라도 났는가입니다.
"""

from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum

from heymoa.application.dto.live.change import DroppedDto
from heymoa.application.dto.live.proposal import ProposalDto
from heymoa.application.dto.live.result import ClassificationResultDto
from heymoa.domain.value_objects.proposals.change import DropReason, Operation
from tests.evaluation.live_context.retraction.dataset import Case
from tests.replay.session import Cycle, ReplayReport

__all__ = ["CaseSummary", "Observation", "Summary", "Verdict", "majority", "observe", "summarize"]

CLOSE_MODE = "CLOSE"


class Verdict(StrEnum):
    HIT = "HIT"
    """양성 — 라벨이 가리킨 대상이 RETRACT 로 닫혔습니다."""
    MISS = "MISS"
    """양성 — 대상이 선별에 있었는데 RETRACT 가 안 났습니다. 이 이슈가 재는 미발생입니다."""
    WRONG_TARGET = "WRONG_TARGET"
    """양성 — RETRACT 는 났는데 다른 명제를 닫았습니다. 남발로 셉니다."""
    NO_TARGET = "NO_TARGET"
    """양성 — 대상이 선별에 없었습니다. 앞 주기가 그 결정을 안 만든 것이라 따로 셉니다."""
    OVERUSE = "OVERUSE"
    """음성 — RETRACT 가 났습니다."""
    CLEAN = "CLEAN"
    """음성 — RETRACT 가 안 났습니다."""
    NO_VOTE = "NO_VOTE"
    """그 회차에 결과가 없습니다(호출 실패). 다수결에서 뺍니다."""


@dataclass(frozen=True, slots=True)
class Observation:
    verdict: Verdict
    emitted_close: int
    """모델이 낸 CLOSE 수. 남은 RETRACT 와 버려진 CLOSE 를 합친 것입니다."""
    dropped_close: int
    """인용 역할 때문에 버려진 CLOSE 수입니다."""


@dataclass(frozen=True, slots=True)
class CaseSummary:
    case: Case
    verdict: Verdict
    votes: tuple[Verdict, ...]

    @property
    def flipped(self) -> bool:
        """회차마다 판정이 갈렸습니다. 한 회차로는 못 가른다는 신호입니다."""
        cast = {vote for vote in self.votes if vote is not Verdict.NO_VOTE}
        return len(cast) > 1


@dataclass(frozen=True, slots=True)
class Summary:
    cases: tuple[CaseSummary, ...]
    rounds: int
    emitted_close: int
    dropped_close: int
    failed_cycles: int = 0
    """모든 보고서에서 결과 없이 끝난 주기의 수입니다. 라벨이 없는 주기도 셉니다."""

    def count(self, verdict: Verdict) -> int:
        return sum(1 for item in self.cases if item.verdict is verdict)

    @property
    def no_votes(self) -> int:
        """결과가 없던 표의 수입니다. 0 이 아니면 그 회차는 판정이 아니라 부분 실패입니다."""
        return sum(item.votes.count(Verdict.NO_VOTE) for item in self.cases)

    @property
    def short_cases(self) -> tuple[CaseSummary, ...]:
        """표가 회차 수보다 적은 케이스입니다. 회차가 0 이거나 세션이 빠진 것입니다."""
        return tuple(item for item in self.cases if len(item.votes) < self.rounds)

    @property
    def complete(self) -> bool:
        """회차가 하나 이상 돌았고, 실패한 주기도 빠진 표도 없습니다. 판정으로 읽어도 되는 조건입니다."""
        return (
            self.rounds >= 1
            and self.failed_cycles == 0
            and self.no_votes == 0
            and not self.short_cases
        )

    @property
    def miss_rate(self) -> float | None:
        """대상이 있던 양성 중 안 닫힌 비율입니다. `NO_TARGET` 은 분모에서 뺍니다."""
        judged = (
            self.count(Verdict.HIT) + self.count(Verdict.MISS) + self.count(Verdict.WRONG_TARGET)
        )
        return None if judged == 0 else self.count(Verdict.MISS) / judged

    @property
    def overuse_rate(self) -> float | None:
        """전체 케이스 중 엉뚱한 것을 닫은 비율입니다. 음성의 RETRACT 와 양성의 오표적을 합칩니다."""
        total = len(self.cases)
        if total == 0:
            return None
        return (self.count(Verdict.OVERUSE) + self.count(Verdict.WRONG_TARGET)) / total

    def to_json(self, **extra: object) -> dict[str, object]:
        return {
            "cases": len(self.cases),
            "positives": sum(1 for item in self.cases if item.case.positive),
            "negatives": sum(1 for item in self.cases if not item.case.positive),
            "rounds": self.rounds,
            "verdicts": {verdict.value: self.count(verdict) for verdict in Verdict},
            "miss_rate": self.miss_rate,
            "overuse_rate": self.overuse_rate,
            "flipped": sum(1 for item in self.cases if item.flipped),
            "no_votes": self.no_votes,
            "failed_cycles": self.failed_cycles,
            "short_cases": len(self.short_cases),
            "complete": self.complete,
            "emitted_close": self.emitted_close,
            "dropped_close": self.dropped_close,
            "flipped_cases": [
                f"{item.case.session}#{item.case.sequence}" for item in self.cases if item.flipped
            ],
            **extra,
        }


def observe(
    case: Case, result: ClassificationResultDto | None, shown: Sequence[ProposalDto]
) -> Observation:
    """주기 하나의 결과로 케이스 하나를 판정합니다."""
    if result is None:
        return Observation(Verdict.NO_VOTE, 0, 0)
    retracts = [change for change in result.changes if change.operation is Operation.RETRACT]
    dropped = [drop for drop in result.drops if _is_close(drop)]
    emitted = len(retracts) + len(dropped)
    invalid = sum(1 for drop in dropped if drop.reason is DropReason.INVALID_EVIDENCE_ROLE)
    if not case.positive:
        return Observation(Verdict.OVERUSE if retracts else Verdict.CLEAN, emitted, invalid)
    targeted = any(
        change.target is not None and change.target.created_sequence == case.links_to
        for change in retracts
    )
    if targeted:
        verdict = Verdict.HIT
    elif retracts:
        verdict = Verdict.WRONG_TARGET
    elif any(item.created_sequence == case.links_to for item in shown):
        verdict = Verdict.MISS
    else:
        verdict = Verdict.NO_TARGET
    return Observation(verdict, emitted, invalid)


def majority(votes: Sequence[Verdict]) -> Verdict:
    """회차 다수결입니다. 결과 없는 회차는 빼고, 동점이면 나쁜 쪽(미발생·남발)을 고릅니다."""
    cast = [vote for vote in votes if vote is not Verdict.NO_VOTE]
    if not cast:
        return Verdict.NO_VOTE
    counts = Counter(cast)
    top = max(counts.values())
    tied = [vote for vote, count in counts.items() if count == top]
    return min(tied, key=_SEVERITY.index)


_SEVERITY = [
    Verdict.OVERUSE,
    Verdict.WRONG_TARGET,
    Verdict.MISS,
    Verdict.NO_TARGET,
    Verdict.HIT,
    Verdict.CLEAN,
    Verdict.NO_VOTE,
]
"""동점을 풀 때 앞에 있는 것을 고릅니다. 좋게 보는 쪽으로 기울지 않게 합니다."""


def summarize(cases: Sequence[Case], rounds: Mapping[str, Sequence[ReplayReport]]) -> Summary:
    """세션별 회차 보고서 목록으로 전체를 접습니다."""
    summaries: list[CaseSummary] = []
    emitted = dropped = 0
    round_count = max((len(reports) for reports in rounds.values()), default=0)
    failed = sum(
        1
        for reports in rounds.values()
        for report in reports
        for cycle in report.cycles
        if cycle.result is None
    )
    for case in cases:
        votes: list[Verdict] = []
        for report in rounds.get(case.session, ()):
            cycle = _cycle_for(report, case.sequence)
            observation = (
                Observation(Verdict.NO_VOTE, 0, 0)
                if cycle is None
                else observe(case, cycle.result, cycle.snapshot.proposals)
            )
            votes.append(observation.verdict)
            emitted += observation.emitted_close
            dropped += observation.dropped_close
        summaries.append(CaseSummary(case, majority(votes), tuple(votes)))
    return Summary(tuple(summaries), round_count, emitted, dropped, failed)


def _cycle_for(report: ReplayReport, sequence: int) -> Cycle | None:
    return next(
        (cycle for cycle in report.cycles if cycle.from_sequence <= sequence <= cycle.to_sequence),
        None,
    )


def _is_close(drop: DroppedDto) -> bool:
    return isinstance(drop.raw, dict) and drop.raw.get("mode") == CLOSE_MODE
