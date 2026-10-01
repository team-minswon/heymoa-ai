"""안건 경계·안건 해석·결정 종합 호출이 주고받는 값입니다.

모델은 명제를 입력에 실린 순서의 1 기반 번호로 가리킵니다. 초안은 번호를 그대로 옮기고, 번호를
명제로 되돌리고 범위를 검사하는 것은 application 의 몫입니다. 세 호출이 같은 번호 규칙을 나눠 써서
한 파일에 둡니다.
"""

from dataclasses import dataclass

from heymoa.application.dto.meeting_analysis.input import MeetingInput, MeetingProposal
from heymoa.application.dto.meeting_analysis.summary import RelationKey, SummarySentence

__all__ = [
    "AgendaDraft",
    "AgendaReadingDraft",
    "AgendaReadingInput",
    "DecisionSynthesisDraft",
    "DecisionSynthesisInput",
    "NumberedSentenceDraft",
]


@dataclass(frozen=True, slots=True)
class AgendaDraft:
    """안건 하나가 시작하는 자리와 제목입니다.

    자리는 명제를 첫 인용 발화 순으로 늘어놓은 목록의 1 기반 번호입니다(`order_proposals`).
    """

    start: int
    title: str


@dataclass(frozen=True, slots=True)
class NumberedSentenceDraft:
    text: str
    proposals: tuple[int, ...]
    """근거 명제의 1 기반 번호입니다. 그 호출 입력의 `proposals` 순서를 가리킵니다."""


@dataclass(frozen=True, slots=True)
class AgendaReadingInput:
    """처리 단위 하나의 해석 입력입니다. 근거 발화는 `meeting` 에서 찾습니다."""

    meeting: MeetingInput
    proposals: tuple[MeetingProposal, ...]
    """발화 순입니다. 모델이 보는 번호가 이 순서입니다."""
    relations: tuple[RelationKey, ...]
    """두 끝이 모두 `proposals` 안에 있는 관계입니다. 관계 해석을 끄면 비웁니다."""


@dataclass(frozen=True, slots=True)
class AgendaReadingDraft:
    title: str
    description: tuple[NumberedSentenceDraft, ...]
    conclusions: tuple[NumberedSentenceDraft, ...]
    open_items: tuple[NumberedSentenceDraft, ...]


@dataclass(frozen=True, slots=True)
class DecisionSynthesisInput:
    proposals: tuple[MeetingProposal, ...]
    """도입 후보인 결정·할 일입니다. 발화 순이라 번호가 클수록 회의 뒤쪽입니다."""
    conclusions: tuple[SummarySentence, ...]
    """안건 해석의 결론입니다. 해석과 동시에 돌면 비어 있습니다."""


@dataclass(frozen=True, slots=True)
class DecisionSynthesisDraft:
    headline: str
    decisions: tuple[NumberedSentenceDraft, ...]
