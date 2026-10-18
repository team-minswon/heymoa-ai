"""쌍의 출처와 근거를 모델 입력으로 옮깁니다."""

from heymoa.application.dto.meeting_analysis.meeting_links import LinkEvidenceDto
from heymoa.application.dto.meeting_analysis.relation_pairs import (
    RelationPairsDto,
    RelationTargetDto,
)
from heymoa.application.identifiers.tsid import Tsid

__all__ = ["render_relation_pairs"]


def render_relation_pairs(inputs: RelationPairsDto) -> str:
    lines = []
    for index, pair in enumerate(inputs.pairs, start=1):
        lines.append(f"H{index}")
        if pair.hypothesis is not None:
            lines.append(f"  후보 가설: {pair.hypothesis.value}")
        lines.append(
            f"  앞 항목 {_origin(pair.target, inputs.note_id)} ({pair.target.kind.value}) {pair.target.content}"
        )
        lines.extend(_evidence(pair.target.evidence))
        lines.append(f"  뒤 명제 [현재 회의] ({pair.source.kind.value}) {pair.source.content}")
        lines.extend(_evidence(pair.source.evidence))
    return "\n".join(lines)


def _origin(target: RelationTargetDto, current_note: Tsid) -> str:
    if target.note_id is None:
        return "[프로젝트 승격 항목]"
    if target.note_id == current_note:
        return "[현재 회의의 앞 명제]"
    date = f" · 시작 {target.started_at.date().isoformat()}" if target.started_at else ""
    return f"[이전 회의{date}]"


def _evidence(lines: tuple[LinkEvidenceDto, ...]) -> list[str]:
    return [f"    근거 #{line.sequence} {line.speaker or '?'}: {line.text}" for line in lines]
