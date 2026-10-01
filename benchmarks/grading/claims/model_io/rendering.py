"""주장 단위 판정 과제의 프롬프트를 입력으로 채웁니다.

`<태그>{…}</태그>` 자리는 태그 이름으로, 태그 밖 `{…}` 자리는 자리 글자 그대로 찾아 채웁니다. 파일의 자리를
못 채우거나 쓰지 않은 값이 남으면 오류입니다 — 프롬프트를 고쳤는데 코드가 따라오지 않은 것입니다.
"""

import re
from collections.abc import Iterable, Mapping

from benchmarks.experiment.definition import Workflow
from benchmarks.grading.claims.model_io.inputs import (
    CoverageInput,
    DecompositionInput,
    EvidenceScope,
    LabelInput,
    Numbered,
    PairInput,
    Proposition,
    RelationInput,
    SourceText,
    Span,
    Summary,
)
from benchmarks.grading.claims.templates import (
    ClaimPromptSnapshot,
    ClaimTask,
    load_prompt,
    load_relation_kinds,
)

__all__ = [
    "lane_prompt_texts",
    "render_coverage",
    "render_decomposition",
    "render_label",
    "render_pair",
    "render_relation",
]

_SLOT = re.compile(r"<(?P<tag>[^<>/\s]+)>\{[^{}\n]+\}</(?P=tag)>|\{(?P<bare>[^{}\n]+)\}")

_LANE_SLOT = "lane 별 문장 하나"
_LANE_OPTION = re.compile(r'^- (?P<lane>[^:\n]+): "(?P<sentence>[^\n]*)"\n', re.MULTILINE)
"""프롬프트 파일에서 lane 별 근거 범위 문장을 적은 줄입니다. 고른 한 줄만 자리에 싣고 목록은 지웁니다."""

_LANE_NAME = {
    Workflow.LIVE: "실시간 배치",
    Workflow.ANALYSIS: "회의 뒤 분석",
    Workflow.MEETING_SUMMARY: "회의 뒤 분석",
    Workflow.SUMMARY_LOSS: "회의 뒤 분석",
    Workflow.MEETING_EVALUATION: "회의 뒤 분석",
    Workflow.CHAT: "채팅",
}
"""자리마다 프롬프트의 근거 범위 문장을 고르는 lane 이름입니다. 회의 뒤 분석 자리들은 회의 끝까지의 전사를 봅니다."""

_KINDS_SLOT = "관계의 정의 버전에 맞는 종류마다 이름·뜻·방향 한 줄"

_BARE_SOURCE_LANES = frozenset({Workflow.LIVE})
"""원천 머리를 `원천 {id}` 한 줄로 싣는 lane 입니다. APP-600 이 이 모양의 입력으로 판정 기준을 동결했습니다.

나머지 lane 은 `<원천 id="…">` 로 싣습니다. 한 줄 머리는 판정자가 `source_id` 에 "원천 answer" 를 베껴 적게 합니다. 동결이 풀리면 이 집합을 비웁니다.
"""


def lane_prompt_texts(snapshot: ClaimPromptSnapshot, workflow: Workflow) -> dict[str, str]:
    """`workflow` 자리의 판정자에게 실제로 보이는 판정자 소유 문장입니다. 평가 버전은 이것에 묶습니다.

    `label` 은 다른 lane 의 근거 범위 줄을 지우고 이 lane 의 줄을 채운 템플릿이고, 나머지는 파일 그대로입니다.
    그래서 한 lane 의 문장을 고쳐도 다른 lane 이 묶은 평가 버전은 바뀌지 않습니다. 라벨 판정이 없는 자리는
    고를 lane 문장이 없으니 파일 그대로입니다.
    """
    if workflow not in _LANE_NAME:
        return dict(snapshot.texts)
    label = ClaimTask.LABEL.value
    return snapshot.texts | {label: _lane_template(snapshot.texts[label], workflow)}


def render_decomposition(
    subject: DecompositionInput, snapshot: ClaimPromptSnapshot | None = None
) -> str:
    text = "\n\n".join(_source(source, subject.lane) for source in subject.sources)
    template = (
        snapshot.prompt(ClaimTask.DECOMPOSITION)
        if snapshot
        else load_prompt(ClaimTask.DECOMPOSITION)
    )
    return _fill(template, {"글": text})


def render_label(subject: LabelInput, snapshot: ClaimPromptSnapshot | None = None) -> str:
    loaded = snapshot.prompt(ClaimTask.LABEL) if snapshot else load_prompt(ClaimTask.LABEL)
    template = _lane_template(loaded, subject.lane)
    history = "\n\n".join(
        f"질문: {exchange.question}\n답: {exchange.answer}" for exchange in subject.history
    )
    return _fill(
        template,
        {
            "범위": _scope(subject.scope),
            "대화_이력": history or "없음",
            "근거": _numbered(subject.evidence),
            "주장": subject.claim,
            "인용": _numbers(subject.citations),
        },
    )


def render_coverage(subject: CoverageInput, snapshot: ClaimPromptSnapshot | None = None) -> str:
    numbers = [sentence.number for sentence in subject.sentences]
    loaded = Span(min(numbers), max(numbers)) if numbers else None
    return _fill(
        snapshot.prompt(ClaimTask.COVERAGE) if snapshot else load_prompt(ClaimTask.COVERAGE),
        {
            "범위": f"전체 문장 수: {subject.total_sentences}\n실은 문장: {_span(loaded)}",
            "기준_주장": f"{subject.claim} (종류: {subject.kind.value})",
            "후보_요약": _numbered(subject.sentences),
        },
    )


def render_relation(subject: RelationInput, snapshot: ClaimPromptSnapshot | None = None) -> str:
    relation_kinds = (
        snapshot.relation_kinds(subject.family) if snapshot else load_relation_kinds(subject.family)
    )
    kinds = "\n".join(
        f"- {kind}: {text.label}. 방향 {text.direction}" for kind, text in relation_kinds.items()
    )
    return _fill(
        snapshot.prompt(ClaimTask.RELATION) if snapshot else load_prompt(ClaimTask.RELATION),
        {
            _KINDS_SLOT: kinds,
            "범위": _scope(subject.scope),
            "판정_기준_시점": subject.reference_point,
            "출발_명제": _proposition(subject.source),
            "도착_명제": _proposition(subject.target),
            "관계": _relation(subject),
            "근거": _numbered(subject.evidence),
        },
    )


def render_pair(
    subject: PairInput,
    first: Summary,
    second: Summary,
    snapshot: ClaimPromptSnapshot | None = None,
) -> str:
    """`first` 를 요약 가에, `second` 를 요약 나에 싣습니다. 순서를 바꿔 두 번 부를 때 씁니다."""
    return _fill(
        snapshot.prompt(ClaimTask.PAIR) if snapshot else load_prompt(ClaimTask.PAIR),
        {"전사": _numbered(subject.transcript), "요약_가": first.text, "요약_나": second.text},
    )


def _fill(template: str, slots: Mapping[str, str]) -> str:
    used: set[str] = set()

    def replace(found: re.Match[str]) -> str:
        tag = found.group("tag")
        key = tag or found.group("bare")
        if key not in slots:
            raise KeyError(f"프롬프트 자리를 채울 값이 없습니다: {key}")
        used.add(key)
        return f"<{tag}>{slots[key]}</{tag}>" if tag else slots[key]

    filled = _SLOT.sub(replace, template)
    if unused := sorted(set(slots) - used):
        raise KeyError(f"프롬프트에 없는 자리입니다: {unused}")
    return filled


def _lane_template(template: str, workflow: Workflow) -> str:
    sentences = {found["lane"]: found["sentence"] for found in _LANE_OPTION.finditer(template)}
    if set(sentences) != set(_LANE_NAME.values()):
        raise KeyError(f"프롬프트의 lane 별 근거 범위 문장이 맞지 않습니다: {sorted(sentences)}")
    slot = f"{{{_LANE_SLOT}}}"
    if template.count(slot) != 1:
        raise KeyError(f"프롬프트 자리가 하나가 아닙니다: {_LANE_SLOT}")
    return _LANE_OPTION.sub("", template).replace(slot, sentences[_LANE_NAME[workflow]])


def _source(source: SourceText, lane: Workflow) -> str:
    lines = _numbered(source.lines)
    if lane in _BARE_SOURCE_LANES:
        return f"원천 {source.source_id}\n{lines}"
    return f'<원천 id="{source.source_id}">\n{lines}\n</원천>'


def _relation(subject: RelationInput) -> str:
    lines = [f"종류: {subject.kind}", f"판단 상태: {subject.judgment}"]
    if subject.family.has_conditions():
        lines.append(f"조건: {subject.conditions or '없음'}")
    lines += [f"도구가 적은 이유: {subject.reason}", f"인용 근거: {_numbers(subject.citations)}"]
    return "\n".join(lines)


def _proposition(proposition: Proposition) -> str:
    return (
        f"종류: {proposition.kind}\n내용: {proposition.content}\n"
        f"관계 생성 입력에서의 상태: {proposition.status}\n"
        f"인용 근거: {_numbers(proposition.citations)}"
    )


def _scope(scope: EvidenceScope) -> str:
    return f"필요한 범위: {_span(scope.required)}\n실은 범위: {_span(scope.loaded)}"


def _span(span: Span | None) -> str:
    return "없음" if span is None else f"[{span.first}]~[{span.last}]"


def _numbered(pieces: Iterable[Numbered]) -> str:
    return "\n".join(f"[{piece.number}] {piece.text}" for piece in pieces)


def _numbers(numbers: Iterable[int]) -> str:
    return ", ".join(f"[{number}]" for number in numbers) or "없음"
