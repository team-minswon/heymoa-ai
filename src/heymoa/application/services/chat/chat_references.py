"""한 대화에서 모델이 번호로 가리키는 것들의 표입니다.

회의록·프로젝트·승인 항목·관계·근거·명제는 TSID 로 옵니다. 모델에게는 실린 순서의 번호
(`N3`·`P1`·`K7`·`R2`·`E5`·`D4`)로 보이고, 도구는 그 번호를 받아 여기서 id 로 되돌립니다. 번호는 먼저 실린
순서이고 같은 것이 다시 실려도(목록과 검색 결과에 같은 회의록) 바뀌지 않습니다.

**대화 단위입니다.** 이력에는 지난 턴의 도구 호출(`meeting_summary(note="N1")`)이 그대로 남고 승인
재개는 새 프로세스일 수 있어, 번호가 턴마다 다시 매겨지면 같은 번호가 다른 회의록을 가리킵니다.
그래서 표를 checkpoint state 에 남기고 턴마다 이어 받습니다(`to_state`·`merge_state`).

id 를 그대로 보이던 때는 모델이 13자 TSID 를 옮겨 적다 한 글자를 틀렸고, 그 실패는 서버의 404 로
한 왕복 뒤에야 드러났습니다. 실시간·분석 lane 이 번호로 답하게 한 것과 같은 이유입니다.
"""

import re
from collections.abc import Callable, Hashable, Mapping
from dataclasses import dataclass, field
from typing import Any

from heymoa.application.dto.project_analysis.input import ApprovedReferenceDto
from heymoa.application.identifiers.ordinals import OrdinalTable
from heymoa.application.identifiers.tsid import Tsid, parse_tsid

__all__ = ["ChatReferences", "KnowledgeHandle", "ProposalHandle"]

_LABEL = re.compile(r"(?<![0-9A-Za-z])[NPKRED]\d+(?![0-9A-Za-z])")


@dataclass(frozen=True, slots=True)
class KnowledgeHandle:
    """모델이 번호로 가리키는 승인 항목입니다. 도구가 서버에 다시 물을 때 필요한 것 전부입니다."""

    project_id: str
    approval_version: int
    reference: ApprovedReferenceDto


@dataclass(frozen=True, slots=True)
class ProposalHandle:
    """모델이 번호로 가리키는 명제입니다. 명제는 회의에 딸려서, 열 때 그 회의의 피드를 읽습니다."""

    note_id: str
    proposal_id: str


@dataclass(slots=True)
class ChatReferences:
    notes: OrdinalTable[str] = field(default_factory=lambda: OrdinalTable(prefix="N"))
    projects: OrdinalTable[str] = field(default_factory=lambda: OrdinalTable(prefix="P"))
    items: OrdinalTable[KnowledgeHandle] = field(default_factory=lambda: OrdinalTable(prefix="K"))
    relations: OrdinalTable[Tsid] = field(default_factory=lambda: OrdinalTable(prefix="R"))
    evidence: OrdinalTable[Tsid] = field(default_factory=lambda: OrdinalTable(prefix="E"))
    proposals: OrdinalTable[ProposalHandle] = field(
        default_factory=lambda: OrdinalTable(prefix="D")
    )
    proposal_titles: dict[str, str] = field(default_factory=dict)
    """명제 번호(`D3`) → 이 턴의 지도가 실은 종류와 내용 앞부분입니다. 단계 줄이 무엇을 여는지 말할 때 씁니다.

    번호와 달리 턴마다 지도에서 다시 채우므로 state 에 남기지 않습니다. 열쇠를 `ProposalHandle` 로
    바꾸지 않습니다 — 도구 호출이 실행 맥락을 통째로 복사할 때 값 객체 열쇠는 턴을 깨뜨립니다."""

    names: dict[str, str] = field(default_factory=dict)
    """번호(`N3`) → 화면에서 부를 이름(회의 제목, 프로젝트 이름, 항목 앞부분)입니다.

    번호는 내부 표기라 화면에 나가는 글에서는 이 이름으로 바꿉니다. 번호를 매기는 렌더가 이름을 같이
    적고, 번호와 함께 state 에 남아 다음 턴의 글도 같은 이름으로 바꿉니다."""

    def named(self, label: str, text: str) -> str:
        """번호의 화면 이름을 적고 번호를 그대로 돌려줍니다. 빈 이름은 적지 않습니다."""
        if text.strip():
            self.names[label] = text.strip()
        return label

    def screen_name(self, label: str, *, kinds: Mapping[str, str] | None = None) -> str:
        """화면에서 그 번호 대신 쓸 말입니다. 이름을 모르면 종류 이름입니다."""
        return (
            self.names.get(label)
            or self.proposal_titles.get(label)
            or (kinds if kinds is not None else _KINDS)[label[:1]]
        )

    def resolves(self, label: str) -> bool:
        """답의 표식이 가리키는 번호가 이 표에 있나. 접두사가 표를 고릅니다."""
        tables: dict[str, OrdinalTable[Any]] = {
            "N": self.notes,
            "P": self.projects,
            "K": self.items,
            "R": self.relations,
            "E": self.evidence,
            "D": self.proposals,
        }
        table = tables.get(label[:1])
        return table is not None and table.item_at(label) is not None

    def labels_in(self, text: str) -> list[str]:
        """글에 든 번호 중 이 표에 있는 것입니다. 표에 없는 같은 꼴의 낱말(`E2` 같은 제품명)은 세지 않습니다."""
        return [each for each in _LABEL.findall(text) if self.resolves(each)]

    def to_state(self) -> dict[str, Any]:
        """checkpoint 에 남길 모양입니다. 번호 순서가 곧 목록 순서라 번호는 안 적습니다."""
        return {
            "notes": list(self.notes),
            "projects": list(self.projects),
            "items": [_handle_state(handle) for handle in self.items],
            "relations": [str(each) for each in self.relations],
            "evidence": [str(each) for each in self.evidence],
            "proposals": [
                {"note_id": each.note_id, "proposal_id": each.proposal_id}
                for each in self.proposals
            ],
            "names": dict(self.names),
        }

    def merge_state(self, value: object) -> None:
        """지난 턴의 정상 접두 표만 복구합니다.

        손상 항목을 건너뛰고 뒤 항목을 당기면 과거 번호가 다른 대상을 가리킵니다. 그래서 표마다
        첫 손상 지점에서 복구를 멈추되, 다른 표와 Agent 턴은 계속 살립니다.
        """
        if not isinstance(value, Mapping):
            return
        _restore(self.notes, value.get("notes"), _string_of)
        _restore(self.projects, value.get("projects"), _string_of)
        _restore(self.items, value.get("items"), _handle_of)
        _restore(self.relations, value.get("relations"), _tsid_of)
        _restore(self.evidence, value.get("evidence"), _tsid_of)
        _restore(self.proposals, value.get("proposals"), _proposal_of)
        names = value.get("names")
        if isinstance(names, Mapping):
            # 복원이 멈춘 번호의 이름은 버립니다. 그 번호를 이번 턴에 다른 대상이 받으면 옛 이름이 붙습니다.
            self.names.update(
                {
                    str(k): v
                    for k, v in names.items()
                    if isinstance(v, str) and self.resolves(str(k))
                }
            )


_KINDS = {"N": "회의", "P": "프로젝트", "K": "항목", "R": "관계", "E": "근거", "D": "요약"}
"""이름을 모르는 번호를 화면에서 부를 종류 이름입니다."""


def _handle_state(handle: KnowledgeHandle) -> dict[str, Any]:
    return {
        "project_id": handle.project_id,
        "approval_version": handle.approval_version,
        "id": str(handle.reference.id),
        "revision": handle.reference.revision,
    }


def _handle_of(entry: object) -> KnowledgeHandle | None:
    if not isinstance(entry, Mapping):
        return None
    project_id = entry.get("project_id")
    approval_version = entry.get("approval_version")
    identifier = entry.get("id")
    revision = entry.get("revision")
    if (
        not isinstance(project_id, str)
        or not project_id
        or not isinstance(approval_version, int)
        or isinstance(approval_version, bool)
        or approval_version < 0
        or not isinstance(identifier, str)
        or not isinstance(revision, int)
        or isinstance(revision, bool)
    ):
        return None
    try:
        return KnowledgeHandle(
            project_id,
            approval_version,
            ApprovedReferenceDto(parse_tsid(identifier), revision),
        )
    except ValueError:
        return None


def _proposal_of(entry: object) -> ProposalHandle | None:
    if not isinstance(entry, Mapping):
        return None
    note_id, proposal_id = entry.get("note_id"), entry.get("proposal_id")
    if not isinstance(note_id, str) or not note_id or not isinstance(proposal_id, str):
        return None
    return ProposalHandle(note_id, proposal_id) if proposal_id else None


def _restore[T: Hashable](
    table: OrdinalTable[T], value: object, convert: Callable[[object], T | None]
) -> None:
    if not isinstance(value, list | tuple):
        return
    for index, raw in enumerate(value, 1):
        item = convert(raw)
        if item is None:
            return
        existing = table.item_at(index)
        if existing is not None:
            if existing != item:
                return
            continue
        if item in table:
            return
        table.add_item(item)


def _string_of(value: object) -> str | None:
    return value if isinstance(value, str) and value else None


def _tsid_of(value: object) -> Tsid | None:
    if not isinstance(value, str):
        return None
    try:
        return parse_tsid(value)
    except ValueError:
        return None
