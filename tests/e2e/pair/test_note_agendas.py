"""회의 중 안건 확정이 server 안건 행을 실제 계약대로 읽고 교체하는지 봅니다(APP-1054 · APP-925)."""

import json
import subprocess
from collections.abc import Callable
from typing import Any

import pytest

from tests.e2e.pair.conftest import COMPOSE, COMPOSE_FILE, NOTE, wait_until

pytestmark = pytest.mark.pair

Sql = Callable[[str], str]

CALL = """
import asyncio, json, sys
from heymoa.application.dto.agendas import AgendaDto, NoteAgendasDto
from heymoa.application.identifiers.tsid import parse_tsid
from heymoa.infrastructure.container.adapters import build_server_client
from heymoa.infrastructure.container.config import Settings
from heymoa.infrastructure.server.agendas import HttpNoteAgendas


async def main() -> None:
    note, proposal, as_of = parse_tsid(sys.argv[1]), parse_tsid(sys.argv[2]), int(sys.argv[3])
    agendas = HttpNoteAgendas(build_server_client(Settings.from_env().server))
    try:
        new = AgendaDto(None, "new-1", "결제 안정화", False, (proposal,))
        saved = await agendas.save_agendas(note, NoteAgendasDto(as_of, (new,)))
        loaded = await agendas.load_agendas(note)
        print(json.dumps({
            "saved": [[str(a.agenda_id), a.title, [str(p) for p in a.proposal_ids]] for a in saved.agendas],
            "loaded": [[str(a.agenda_id), a.title] for a in loaded.agendas],
            "as_of": loaded.as_of_sequence,
        }))
    except Exception as error:
        print(json.dumps({"error": type(error).__name__}))


asyncio.run(main())
"""
"""새 안건 하나(ref)를 명제 하나와 함께 쓰고 다시 읽습니다. 실패하면 오류 종류만 냅니다."""


@pytest.fixture(scope="module")
def proposal(seeded: None, server_sql: Sql) -> str:
    """실시간 lane 이 이 회의에 세운 열린 명제 하나입니다."""
    sql = (
        "SELECT p.proposal_id FROM proposals p "
        "JOIN proposal_changes c ON c.id = p.origin_change_id "
        "JOIN transcript_analysis_runs r ON r.id = c.run_id "
        f"WHERE r.note_id = '{NOTE}' AND p.status = 'OPEN' ORDER BY p.proposal_id LIMIT 1"
    )
    return wait_until(lambda: server_sql(sql), bool, seconds=180)


def test_새_안건은_server_가_id_를_매겨_돌려줍니다(proposal: str) -> None:
    out = _call(NOTE, proposal, 1)
    assert [title for _, title, _ in out["saved"]] == ["결제 안정화"]


def test_쓴_안건을_다시_읽으면_같은_id_와_반영_sequence_입니다(proposal: str) -> None:
    out = _call(NOTE, proposal, 2)
    assert (out["loaded"], out["as_of"]) == ([[out["saved"][0][0], "결제 안정화"]], 2)


def test_다른_회의의_명제를_넣으면_거절입니다(proposal: str) -> None:
    out = _call(NOTE, "0AAAAAAAAAAAA", 3)
    assert out == {"error": "NoteAgendasRejectedError"}


def test_끝난_노트도_회의_뒤_분석이_안건을_쓰기_전에는_받습니다(
    proposal: str, server_sql: Sql
) -> None:
    """실시간의 끝 마무리가 끝난 노트에 쓰는 자리입니다(APP-1116)."""
    server_sql(f"UPDATE notes SET meeting_status='ENDED', updated_at=now() WHERE id='{NOTE}'")
    try:
        out = _call(NOTE, proposal, 4)
    finally:
        server_sql(
            f"UPDATE notes SET meeting_status='IN_PROGRESS', updated_at=now() WHERE id='{NOTE}'"
        )
    assert out["as_of"] == 4


def test_회의_뒤_분석이_안건을_쓴_노트에_쓰면_회의_종료입니다(
    proposal: str, server_sql: Sql
) -> None:
    server_sql(
        "UPDATE notes SET meeting_status='ENDED', agenda_analysis_request_id='0000000000001',"
        f" updated_at=now() WHERE id='{NOTE}'"
    )
    try:
        out = _call(NOTE, proposal, 5)
    finally:
        server_sql(
            "UPDATE notes SET meeting_status='IN_PROGRESS', agenda_analysis_request_id=NULL,"
            f" updated_at=now() WHERE id='{NOTE}'"
        )
    assert out == {"error": "NoteMeetingEndedError"}


def _call(note: str, proposal: str, as_of: int) -> dict[str, Any]:
    done = subprocess.run(
        [
            "docker",
            "compose",
            "-f",
            COMPOSE_FILE,
            "exec",
            "-T",
            "ai",
            "python",
            "-c",
            CALL,
            note,
            proposal,
            str(as_of),
        ],
        cwd=COMPOSE,
        capture_output=True,
        text=True,
        check=True,
    )
    result: dict[str, Any] = json.loads(done.stdout.strip().splitlines()[-1])
    return result
