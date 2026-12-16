"""자리의 기록 줄을 주장 판정 단위로 푸는지 봅니다. 판정자를 부르지 않습니다."""

from typing import Any

from benchmarks.chat.cases import load_cases
from benchmarks.chat.subjects import chat_statements
from benchmarks.grading.claims.model_io.inputs import Exchange
from benchmarks.live.subjects import live_statements
from benchmarks.project.cases import read_relation_case
from benchmarks.project.claims import project_relation_units
from heymoa.application.dto.live import ChangeDto, LiveSnapshotDto
from heymoa.domain.value_objects.proposals.proposal import ProposalKind
from tests.paths import DATASETS
from tests.unit.benchmarks.live.scripted import (
    ScriptedClassifier,
    cite,
    create,
    run_session,
    session_named,
)

CHAT = load_cases(DATASETS / "samples" / "chatbot-golden-11")["note-multiturn-coref"]
PRICE = read_relation_case(
    DATASETS
    / "samples"
    / "synthetic-meeting-project-relation-cases-26"
    / "01-orbit-price-replaces.json"
)


def _turns(*answers: str) -> dict[str, Any]:
    return {"turns": [{"answer": answer, "contexts": []} for answer in answers]}


def test_채팅_턴은_앞_턴의_질문과_답을_대화_이력으로_싣는다() -> None:
    units = chat_statements(_turns("검색 작업과 배포 작업입니다", "민수입니다"), CHAT)
    assert units[1].history == (Exchange(CHAT.turns[0].user, "검색 작업과 배포 작업입니다"),)


def test_빈_답의_채팅_턴은_주장_판정_단위가_없다() -> None:
    assert [unit.unit_id for unit in chat_statements(_turns("  ", "민수입니다"), CHAT)] == [
        "turn-2"
    ]


def test_근거_조각이_없는_채팅_턴은_필요한_근거_범위가_없다() -> None:
    (unit,) = chat_statements(_turns("민수입니다"), CHAT)
    assert unit.scope.is_complete()


async def test_실시간_변경의_인용은_발화_번호로_싣는다() -> None:
    def script(snapshot: LiveSnapshotDto) -> tuple[ChangeDto, ...]:
        if snapshot.from_sequence != 1:
            return ()
        return (create(ProposalKind.DECISION, "스테이징만 자동화합니다", cite(snapshot, 3)),)

    session = session_named("syn-live-01-deploy-create")
    row = await run_session(session, ScriptedClassifier(script))
    (unit,) = live_statements(row, session)
    assert unit.citations[("change-1", 1)] == (3,)


def test_프로젝트_관계는_허용_방향을_어기면_판정자에게_보내지_않는다() -> None:
    relation: dict[str, object] = {
        "source": {"id": "000000030AJNM", "revision": 1},
        "target": {"id": "000000030AKHR", "revision": 1, "category": "APPROVED"},
        "target_kind": "DECISION",
        "kind": "COMPLETES",
        "judgment": "PROPOSED",
        "reason": "끝났습니다",
        "conditions": None,
        "citations": [],
        "label": "완료",
        "definition_version": 1,
        "ends_target": False,
    }
    row = {"ok": True, "relations": [relation], "task_changes": [], "dropped": []}
    (unit,) = project_relation_units(row, PRICE)
    assert unit.rejected_by


_SCOPE = "# 이 질문의 범위\n\n### [N1] 결제 회의\n## 요약\n결제를 바꿉니다\n\n### [N2] 배포 회의\n## 요약\n금요일 배포"
_HITS = "- [N1] [00:10] 결제는 카드만 받습니다\n- [N2] [00:20] 배포는 금요일입니다"


def _chat_evidence(*contexts: str) -> list[str]:
    (unit,) = chat_statements({"turns": [{"answer": "답", "contexts": list(contexts)}]}, CHAT)
    return [piece.text for piece in unit.evidence]


def test_채팅_범위_블록은_회의록_번호표마다_근거_조각이다() -> None:
    assert [text.splitlines()[0] for text in _chat_evidence(_SCOPE)] == [
        "# 이 질문의 범위",
        "### [N1] 결제 회의",
        "### [N2] 배포 회의",
    ]


def test_채팅_검색_결과는_번호표_줄마다_근거_조각이다() -> None:
    assert len(_chat_evidence(_HITS)) == 2


def test_번호표가_없는_근거는_한_조각_그대로다() -> None:
    assert _chat_evidence("회의록을 찾지 못했습니다") == ["회의록을 찾지 못했습니다"]


def test_채팅_답의_인용_표식은_그_번호표의_근거_조각_번호로_싣는다() -> None:
    turn = {
        "answer": "배포는 금요일입니다",
        "cited_answer": "배포는 금요일입니다 [N2]",
        "contexts": [_HITS],
    }
    (unit,) = chat_statements({"turns": [turn]}, CHAT)
    assert unit.citations[("answer", 1)] == (2,)
