"""긴 회의 합성 생성기가 지도에 섞는 명제의 모양입니다."""

from typing import Any

from scripts.generate_long_meeting_cases import build
from scripts.long_meeting_cases import CASES
from scripts.long_meeting_vocab import CLAUSES, PROPOSITIONS, TOPICS

CASE = next(case for case in CASES if case.case_id == "long-reversal-annual-discount")
"""손으로 쓴 명제가 하나(번호 01)이고 나머지가 섞음 명제인 회의 하나입니다."""


def _fillers() -> tuple[list[str], list[dict[str, Any]]]:
    raw = build(CASE)
    ((note_id, rows),) = raw["proposal_changes"].items()
    revisions = [each for row in rows for each in row["revisions"]]
    fillers = [each for each in revisions if int(each["proposalId"][-2:]) > 1]
    return raw["note_bodies"][note_id]["transcript"], fillers


def test_섞음_명제는_잡담_줄이_아니라_명제_문장입니다() -> None:
    """잡담 줄(「그건 그렇고 … 어떻게 생각하세요?」)이 명제 지도에 그대로 실렸던 실패입니다."""
    _, fillers = _fillers()

    assert all(each["content"].endswith("다") and "?" not in each["content"] for each in fillers)


def test_섞음_명제는_같은_대상을_말한_줄을_인용합니다() -> None:
    lines, fillers = _fillers()
    subjects = TOPICS[CASE.meetings[0].topic]

    assert all(
        any(
            s in each["content"] and s in lines[each["citations"][0]["sequence"] - 1]
            for s in subjects
        )
        for each in fillers
    )


def test_명제가_될_틀은_잡담_틀_가운데_있습니다() -> None:
    """틀이 하나라도 어긋나면 그 틀로 만든 줄이 없어 섞음 명제 후보가 소리 없이 줄어듭니다."""
    assert all(clause in CLAUSES for clause, _, _ in PROPOSITIONS)
