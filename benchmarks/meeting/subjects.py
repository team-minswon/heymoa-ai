"""회의 뒤 분석 기록 줄을 판정 단위로 풉니다. 영역마다 단위가 다르고 맥락은 같습니다.

맥락은 번호를 붙인 명제 목록과 전사입니다. 산출은 명제·발화를 id 로 가리켜 그 번호로 바꿔 보여 줍니다 —
id 그대로 두면 판정자가 어느 명제·줄인지 못 짚어 근거 등급을 추측으로 매깁니다. 영역이 실패했거나 돌리지
않았으면 단위를 내지 않습니다. 그것은 실패율로 셉니다.
"""

from dataclasses import dataclass
from typing import Any

from benchmarks.datasets.loading import TranscriptSession
from benchmarks.datasets.restore import segment_id_of
from benchmarks.experiment.recording import Row
from benchmarks.grading.models.judge import Subject
from benchmarks.grading.subjects import PROPOSAL_KIND_LABELS, citation_numbers, utterance_line
from benchmarks.meeting.cases import MeetingCase
from benchmarks.meeting.outputs import region_result
from heymoa.application.dto.meeting_analysis.input import MeetingProposalDto
from heymoa.application.dto.meeting_analysis.result import AnalysisRegion, EvaluationAxis

__all__ = ["analysis_subjects", "evaluation_subjects", "relation_subjects", "summary_subjects"]

_AXIS_LABELS = {
    EvaluationAxis.DECISION_CLARITY: "결정의 명확성",
    EvaluationAxis.ACTION_SPECIFICITY: "할 일의 구체성",
    EvaluationAxis.REMAINING_QUESTIONS: "남은 논점",
}
_SECTION_LABELS = {"overview": "개요", "action_items": "할 일", "decisions": "결정"}


def analysis_subjects(row: dict[str, Any], session: TranscriptSession) -> tuple[Subject, ...]:
    """옛 회의 분석 항목마다 번호 붙인 전사와 근거 줄을 판정 단위로 묶습니다."""
    lines = sorted(session.utterances, key=lambda line: line.sequence)
    numbers = {
        segment_id_of(session.session_id, line.sequence).to_string(): line.sequence
        for line in lines
    }
    transcript = "\n".join(utterance_line(line.sequence, line.speaker, line.text) for line in lines)
    context = f"참여자: {', '.join(session.participants) or '알 수 없음'}\n\n{transcript}"
    return tuple(
        Subject(
            f"{section}-{index}",
            context,
            f"[{_SECTION_LABELS.get(section, section)}] {item['content']}\n"
            f"근거 줄: {citation_numbers(item['evidence'], numbers)}",
        )
        for section, items in row.get("sections", {}).items()
        for index, item in enumerate(items)
    )


def relation_subjects(row: Row, case: MeetingCase) -> tuple[Subject, ...]:
    """관계마다 하나입니다. UNCERTAIN 관계도 내고 판단은 산출에 적어 둡니다."""
    result = region_result(row, AnalysisRegion.RELATIONS)
    if result is None:
        return ()
    numbering = _Numbering.of(case)
    return tuple(
        Subject(
            f"relation-{index}",
            numbering.context,
            f"[{item['label']}] {numbering.proposal(item['source'])} → "
            f"{numbering.proposal(item['target'])} ({item['judgment']})\n"
            f"이유: {item['reason']}\n근거 줄: {numbering.lines(item['citations'])}",
        )
        for index, item in enumerate(result["relations"], 1)
    )


def evaluation_subjects(row: Row, case: MeetingCase) -> tuple[Subject, ...]:
    """평가 관찰마다 하나입니다. 평가 불가로 관찰이 없으면 단위도 없습니다."""
    result = region_result(row, AnalysisRegion.EVALUATION)
    if result is None:
        return ()
    numbering = _Numbering.of(case)
    return tuple(
        Subject(
            f"observation-{index}",
            numbering.context,
            f"[{_AXIS_LABELS[EvaluationAxis(item['axis'])]}] 관찰: {item['observation']}\n"
            f"개선 제안: {item['suggestion']}\n"
            f"근거 명제: {numbering.proposals(item['proposals'])}\n"
            f"근거 줄: {numbering.lines(item['citations'])}",
        )
        for index, item in enumerate(result["observations"], 1)
    )


def summary_subjects(row: Row, case: MeetingCase) -> tuple[Subject, ...]:
    """요약 문장마다 하나입니다. 헤드라인·리드는 묶음을, 단락 문장은 명제를 참조합니다."""
    result = region_result(row, AnalysisRegion.SUMMARY)
    if result is None:
        return ()
    numbering = _Numbering.of(case)
    clusters = "\n".join(
        f"[묶음 {cluster['ordinal']}] "
        + numbering.proposals([member["proposal"] for member in cluster["members"]])
        for cluster in result["clustering"]["clusters"]
    )
    context = f"{numbering.context}\n\n## 묶음\n{clusters}"
    headline = result.get("headline")
    framing = [("headline", headline)] if headline else []
    framing += [(f"lead-{index}", item) for index, item in enumerate(result.get("lead", ()), 1)]
    return (
        *(
            Subject(unit, context, f"{item['text']}\n참조 묶음: {item['clusters']}")
            for unit, item in framing
        ),
        *(
            Subject(
                f"sentence-{paragraph['ordinal']}-{index}",
                context,
                f"[단락 {paragraph['ordinal']} · {paragraph['topic']}] {sentence['text']}\n"
                f"참조 명제: {numbering.proposals(sentence['proposals'])}",
            )
            for paragraph in result["paragraphs"]
            for index, sentence in enumerate(paragraph["sentences"], 1)
        ),
    )


@dataclass(frozen=True, slots=True)
class _Numbering:
    """케이스 입력의 명제 번호(P#)·발화 sequence 와 그 번호로 쓴 맥락입니다."""

    numbers: dict[str, int]
    sequences: dict[str, int]
    context: str

    @classmethod
    def of(cls, case: MeetingCase) -> "_Numbering":
        inputs = case.inputs
        listed = "\n".join(
            f"[P{number}] {PROPOSAL_KIND_LABELS[item.kind]}: {item.content}{_close_suffix(item)}"
            for number, item in enumerate(inputs.proposals, 1)
        )
        transcript = "\n".join(
            utterance_line(line.sequence, line.speaker_id, line.text) for line in inputs.utterances
        )
        return cls(
            {item.reference.id.to_string(): n for n, item in enumerate(inputs.proposals, 1)},
            {line.id.to_string(): line.sequence for line in inputs.utterances},
            f"## 명제\n{listed}\n\n## 전사\n{transcript}",
        )

    def proposal(self, reference: dict[str, Any]) -> str:
        number = self.numbers.get(str(reference["id"]))
        return f"[P{number}]" if number else f"[입력에 없는 명제 {reference['id']}]"

    def proposals(self, references: list[dict[str, Any]]) -> str:
        return ", ".join(self.proposal(reference) for reference in references) or "없음"

    def lines(self, citations: list[str]) -> str:
        return citation_numbers(citations, self.sequences)


def _close_suffix(proposal: MeetingProposalDto) -> str:
    """닫힌 명제는 사유를 붙입니다. 철회된 결론을 최종으로 적은 문장을 판정자가 가려야 합니다."""
    return f" (닫힘: {proposal.close_reason.value})" if proposal.close_reason else ""
