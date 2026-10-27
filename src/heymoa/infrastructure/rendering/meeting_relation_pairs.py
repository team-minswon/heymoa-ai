"""쌍의 출처와 근거를 모델 입력으로 옮깁니다."""

from collections.abc import Mapping

from heymoa.application.dto.meeting_analysis.meeting_links import LinkEvidenceDto
from heymoa.application.dto.meeting_analysis.relation_pairs import (
    RelationPairsDto,
    RelationTargetDto,
)
from heymoa.application.identifiers.tsid import Tsid

__all__ = ["render_relation_pairs"]


def render_relation_pairs(
    inputs: RelationPairsDto, *, labels: Mapping[str, str] | None = None
) -> str:
    lines = []
    for index, pair in enumerate(inputs.pairs, start=1):
        lines.append(f"H{index}")
        if pair.hypothesis is not None:
            lines.append(
                f"  {_label(labels, 'pair_hypothesis', '후보 가설')}: {pair.hypothesis.value}"
            )
        lines.append(
            f"  {_label(labels, 'earlier_item', '앞 항목')} {_origin(pair.target, inputs.note_id, labels)} ({pair.target.kind.value}) {pair.target.content}"
        )
        lines.extend(_evidence(pair.target.evidence, labels))
        lines.append(
            f"  {_label(labels, 'later_proposal', '뒤 명제 [현재 회의]')} ({pair.source.kind.value}) {pair.source.content}"
        )
        lines.extend(_evidence(pair.source.evidence, labels))
    return "\n".join(lines)


def _origin(target: RelationTargetDto, current_note: Tsid, labels: Mapping[str, str] | None) -> str:
    if target.note_id is None:
        return _label(labels, "origin_approved", "[프로젝트 승격 항목]")
    if target.note_id == current_note:
        return _label(labels, "origin_current", "[현재 회의의 앞 명제]")
    date = (
        f" · {_label(labels, 'started', '시작')} {target.started_at.date().isoformat()}"
        if target.started_at
        else ""
    )
    return _label(labels, "origin_past", "[이전 회의{date}]").format(date=date)


def _evidence(lines: tuple[LinkEvidenceDto, ...], labels: Mapping[str, str] | None) -> list[str]:
    return [
        f"    {_label(labels, 'evidence', '근거')} #{line.sequence} {line.speaker or '?'}: {line.text}"
        for line in lines
    ]


def _label(labels: Mapping[str, str] | None, key: str, korean: str) -> str:
    return korean if labels is None else labels[f"code/meeting/input/{key}"]
