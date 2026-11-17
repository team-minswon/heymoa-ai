"""여러 lane 판정 단위가 함께 쓰는 표시 어휘입니다."""

from collections.abc import Iterable, Mapping

from heymoa.domain.value_objects.proposals.proposal import ProposalKind

PROPOSAL_KIND_LABELS = {
    ProposalKind.AGENDA: "안건",
    ProposalKind.DECISION: "결정",
    ProposalKind.ACTION_ITEM: "할 일",
    ProposalKind.ISSUE: "이슈",
    ProposalKind.QUESTION: "질문",
    ProposalKind.STATUS_REPORT: "현황",
    ProposalKind.INSIGHT: "인사이트",
}
"""판정자에게 보이는 명제 종류 이름입니다."""


def utterance_line(sequence: int, speaker: str | None, text: str) -> str:
    """근거 번호가 가리킬 수 있는 발화 한 줄입니다."""
    return f"[{sequence}] {speaker or '화자 미상'}: {text}"


def citation_numbers(citations: Iterable[str], numbers: Mapping[str, int]) -> str:
    """입력 안의 인용을 발화 번호로 바꿔 오름차순으로 적습니다."""
    cited = sorted(numbers[segment] for segment in citations if segment in numbers)
    return ", ".join(f"[{number}]" for number in cited) or "없음"
