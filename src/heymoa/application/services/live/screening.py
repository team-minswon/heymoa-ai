"""새 명제를 모델 밖에서 거르는 규칙을 담습니다.

근거 발화 바로 앞이 물음이고 근거 발화 자체는 물음이 아니면, 그 명제는 물음에 답한 말을 옮긴 것으로 봅니다.
"""

from collections.abc import Mapping
from dataclasses import dataclass, field, replace

from heymoa.application.dto.json_value import JsonValue
from heymoa.application.dto.live import (
    ChangeDto,
    ClassificationResultDto,
    DroppedDto,
    LiveSnapshotDto,
    UtteranceDto,
)
from heymoa.application.interfaces.live.judge import (
    JudgeQuestion,
    JudgeUnavailableError,
    PropositionJudge,
)
from heymoa.application.policies.judgement import JudgementPolicy
from heymoa.domain.value_objects.proposals.change import CitationRole, DropReason, Operation
from heymoa.domain.value_objects.transcript.utterance_text import is_question

__all__ = ["answers_question", "screen_changes"]


def _lines_of(snapshot: LiveSnapshotDto) -> Mapping[int, UtteranceDto]:
    """앞 맥락과 이번 배치를 sequence 로 찾습니다."""
    return {line.sequence: line for line in (*snapshot.window, *snapshot.batch)}


def answers_question(change: ChangeDto, lines: Mapping[int, UtteranceDto]) -> bool:
    """새 명제가 물음에 답한 말을 옮긴 것인지 봅니다. 기존 명제를 바꾸는 변경은 보지 않습니다."""
    if change.operation is not Operation.CREATE:
        return False
    evidence = [c.utterance for c in change.citations if c.role is not CitationRole.REFERENCES]
    if not evidence:
        return False
    before = lines.get(min(line.sequence for line in evidence) - 1)
    if before is None or not is_question(before.text):
        return False
    return not any(is_question(line.text) for line in evidence)


@dataclass(frozen=True, slots=True)
class Screened:
    """거른 뒤의 결과와, 새 명제마다 판정자가 준 점수입니다."""

    result: ClassificationResultDto
    scores: dict[int, float] = field(default_factory=dict)
    """출력 번호 → 판정 점수입니다. 판정을 안 불렀거나 실패했으면 비어 있습니다."""
    judge_error: str | None = None
    answers: int = 0
    """답변 규칙이 버린 수입니다."""
    judged_out: int = 0
    """판정자가 문턱 아래로 버린 수입니다."""
    judge_truncated: int = 0
    """물음 상한을 넘어 판정자에게 싣지 않은 수입니다. 그 명제는 판정 없이 통과했습니다."""


async def screen_changes(
    snapshot: LiveSnapshotDto,
    result: ClassificationResultDto,
    judge: PropositionJudge | None,
    policy: JudgementPolicy,
) -> Screened:
    """답변 규칙으로 거르고, 판정자가 있으면 남은 새 명제를 한 호출로 물어 문턱 아래를 버립니다.

    판정에 실패했거나 물음 상한을 넘어 싣지 못한 새 명제는 판정 없이 통과합니다.
    """
    lines = _lines_of(snapshot)
    kept: list[ChangeDto] = []
    drops = list(result.drops)
    answers = 0
    for change in result.changes:
        if not _screened_kind(change, policy):
            kept.append(change)
        elif policy.answer_rule and answers_question(change, lines):
            drops.append(
                DroppedDto(change.output_ordinal, DropReason.SCREENED_ANSWER, change.content)
            )
            answers += 1
        else:
            kept.append(change)
    scores: dict[int, float] = {}
    error: str | None = None
    truncated = 0
    if judge is not None:
        scores, error, truncated = await _judge_new(judge, policy, lines, kept)
    passed = [c for c in kept if scores.get(c.output_ordinal, 1.0) >= policy.drop_below]
    for change in kept:
        if change not in passed:
            drops.append(
                DroppedDto(change.output_ordinal, DropReason.SCREENED_JUDGE, change.content)
            )
    return Screened(
        replace(result, changes=tuple(passed), drops=tuple(drops)),
        scores,
        error,
        answers,
        len(kept) - len(passed),
        truncated,
    )


def _screened_kind(change: ChangeDto, policy: JudgementPolicy) -> bool:
    return policy.screened_kinds is None or change.kind in policy.screened_kinds


def _question(change: ChangeDto, policy: JudgementPolicy) -> JudgeQuestion | None:
    """이 명제에 던질 물음을 만듭니다. 기존 명제를 바꾸거나 기준이 없는 종류면 묻지 않습니다."""
    criteria = policy.criteria.get(change.kind) if change.kind is not None else None
    if change.operation is not Operation.CREATE or criteria is None:
        return None
    evidence = ",".join(
        str(c.utterance.sequence) for c in change.citations if c.role is not CitationRole.REFERENCES
    )
    return JudgeQuestion(
        f"p{change.output_ordinal}",
        policy.instruction.format(
            evidence=evidence, label=criteria.label, content=change.content or ""
        ),
        criteria.holds,
        criteria.not_holds,
    )


async def _judge_new(
    judge: PropositionJudge,
    policy: JudgementPolicy,
    lines: Mapping[int, UtteranceDto],
    changes: list[ChangeDto],
) -> tuple[dict[int, float], str | None, int]:
    """새 명제를 판정합니다.

    Returns:
        판정 점수, 실패 사유, 상한에 잘린 물음 수입니다.
    """
    questioned = [(c, q) for c in changes if (q := _question(c, policy)) is not None]
    asked = questioned[: policy.max_questions_per_call]
    truncated = len(questioned) - len(asked)
    if not asked:
        return {}, None, truncated
    created = [change for change, _ in asked]
    questions = [question for _, question in asked]
    transcript: list[JsonValue] = [
        {"sequence": seq, "text": line.text} for seq, line in sorted(lines.items())
    ]
    try:
        answered = await judge.score({"transcript": transcript}, questions)
    except JudgeUnavailableError as error:
        return {}, str(error) or type(error).__name__, truncated
    return (
        {
            c.output_ordinal: answered[f"p{c.output_ordinal}"]
            for c in created
            if f"p{c.output_ordinal}" in answered
        },
        None,
        truncated,
    )
