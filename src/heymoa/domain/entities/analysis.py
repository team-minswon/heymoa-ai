from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType

__all__ = ["MAX_EVIDENCE", "AnalysisResult", "MeetingItem", "SourceCandidate"]

MAX_EVIDENCE = 3
"""한 항목이 댈 수 있는 근거의 수입니다. **계약이 정한 값이고 여기가 그 사본입니다** —
`openapi3-ai.yml`의 `MeetingItem.evidence`가 `maxItems: 3`입니다. 계약이 바뀌면 여기도 바꿉니다.

저장의 상한은 heymoa-server가 지키고(DB 제약), 여기서 자르는 것은 **우리가 발행한 계약을
우리가 어기지 않기 위해서**입니다. 둘은 다른 일이라 둘 다 있습니다.
"""


@dataclass(frozen=True, slots=True)
class SourceCandidate:
    """이 항목이 채택한 원장 후보입니다.

    `(candidate_id, revision)`이 그 후보를 가리키는 열쇠입니다. 후보는 내용이 바뀔 때마다
    revision이 오르므로 id만으로는 **어느 시점의 문장을 채택했는지**가 남지 않습니다.
    """

    candidate_id: str
    revision: int


@dataclass(frozen=True, slots=True)
class MeetingItem:
    """회의에서 뽑은 항목 하나와 그 항목이 나온 전사 세그먼트입니다.

    **근거가 없어도 버리지 않습니다.** 근거를 특정하지 못한 것과 항목이 틀린 것은
    다릅니다. 좋은 항목이 근거 매칭 실패만으로 사라지는 편이 더 나쁩니다.
    """

    content: str
    evidence: tuple[str, ...] = ()

    source_candidates: tuple[SourceCandidate, ...] = ()
    """이 항목이 채택한 원장 후보입니다. **비어 있는 것이 정상입니다.**

    종료 분석은 전사를 그대로 읽으므로 원장이 못 잡은 것을 잡습니다. 그때는 채택한 후보가
    없습니다. 억지로 잇게 하면 틀린 연결이 생깁니다.
    """

    def __post_init__(self) -> None:
        """**넘치면 자릅니다. 거절하지 않습니다.**

        모델이 근거를 넷 이상 대는 답이 나옵니다. 그대로 내보내면 우리가 발행한
        `maxItems: 3`을 우리가 어기고, 거절하면 항목 하나가 callback 전체를 막아
        분석이 통째로 유실됩니다. 자르는 것만이 둘 다 피합니다.
        """
        if len(self.evidence) > MAX_EVIDENCE:
            object.__setattr__(self, "evidence", self.evidence[:MAX_EVIDENCE])


@dataclass(frozen=True, slots=True)
class AnalysisResult:
    sections: Mapping[str, tuple[MeetingItem, ...]]
    """없는 키와 빈 목록은 다릅니다. 빈 목록은 뽑을 것이 없었다는 뜻이고,
    키가 없으면 그 섹션이 이 결과에 아예 없는 것입니다."""

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "sections",
            MappingProxyType({key: tuple(items) for key, items in self.sections.items()}),
        )
