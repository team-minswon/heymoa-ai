"""heymoa-ai 가 회의 관계를 server 원장에 덧붙이고, 요약을 중간 콜백으로 먼저 저장하는지 봅니다(APP-922)."""

import json
import subprocess
from collections.abc import Callable

import pytest

from heymoa.application.identifiers.tsid import new_tsid
from tests.e2e.pair.conftest import APPROVED_MEETING, COMPOSE, COMPOSE_FILE, wait_until

pytestmark = pytest.mark.pair

Sql = Callable[[str], str]

RESEND = """
import asyncio, json, sys
from dataclasses import replace
from heymoa.application.identifiers.tsid import parse_tsid
from heymoa.domain.value_objects.relation_lifecycle import RelationEventType
from heymoa.infrastructure.container.config import Settings
from heymoa.infrastructure.container.adapters import build_server_client
from heymoa.domain.value_objects.language import Language
from heymoa.infrastructure.policies.loading import load_policies
from heymoa.infrastructure.server.relation_ledger import HttpRelationLedger


async def main() -> None:
    settings = Settings.from_env()
    policies = load_policies(settings.runtime.policy_manifest_path)
    ledger = HttpRelationLedger(
        build_server_client(settings.server), {language: policies.relations for language in Language}
    )
    note = parse_tsid(sys.argv[1])
    events = [replace(e, type=RelationEventType(sys.argv[3])) for e in (await ledger.find_all_by_note_id(note))[:1]]
    print(json.dumps(list(await ledger.save_all(note, parse_tsid(sys.argv[2]), events, Language.KO))))


asyncio.run(main())
"""
"""원장의 첫 사건을 주어진 종류로 바꿔 주어진 바퀴 키로 보냅니다. 같은 키로 두 번 부르면 전송 중 재시도와 같은 모양입니다."""


def _events(server_sql: Sql, note: str) -> str:
    return server_sql(f"SELECT count(*) FROM relation_events WHERE note_id='{note}'")


@pytest.fixture(scope="module")
def ledgered(analysed: str, server_sql: Sql) -> str:
    """회의 끝 남은 도착분의 관계가 원장에 선 회의입니다."""
    wait_until(lambda: _events(server_sql, analysed), lambda value: value != "0")
    return analysed


def test_같은_바퀴를_다시_보내도_원장_사건이_늘지_않습니다(ledgered: str, server_sql: Sql) -> None:
    key = new_tsid().to_string()
    first = _resend(ledgered, key, "ASSERTED")
    after_first = _events(server_sql, ledgered)
    second = _resend(ledgered, key, "ASSERTED")
    assert (second, _events(server_sql, ledgered)) == (first, after_first)


def _resend(note: str, key: str, kind: str) -> list[str | None]:
    sent = subprocess.run(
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
            RESEND,
            note,
            key,
            kind,
        ],
        cwd=COMPOSE,
        capture_output=True,
        text=True,
        check=True,
    )
    results: list[str | None] = json.loads(sent.stdout.strip().splitlines()[-1])
    return results


def test_요약은_중간_콜백으로_종결보다_먼저_저장됩니다(analysed: str) -> None:
    """server 는 중간 콜백을 저장할 때와 종결을 저장할 때 따로 남깁니다. 요청 A 의 중간 저장이 종결보다 앞서야 합니다."""
    logs = subprocess.run(
        ["docker", "compose", "-f", COMPOSE_FILE, "logs", "--no-color", "server"],
        cwd=COMPOSE,
        capture_output=True,
        text=True,
        check=True,
    ).stdout.splitlines()
    mine = [line for line in logs if f"noteId={analysed}" in line]
    progressed = next(line for line in mine if "중간 저장 완료" in line)
    request = progressed.split("analysisRequestId=")[1].split(",")[0]
    completed = next(
        i for i, line in enumerate(mine) if "종결 저장 완료" in line and request in line
    )
    assert mine.index(progressed) < completed


def _open_ledger_relations(server_sql: Sql) -> str:
    """원장에서 지식으로 옮긴 관계(설명 없음) 중 열린 것의 수입니다."""
    return server_sql(
        "SELECT count(*) FROM knowledge_relations WHERE reason IS NULL AND ended_at IS NULL"
    )


def test_확정_뒤_원장에_온_관계_변화가_지식에_이어집니다(approved: int, server_sql: Sql) -> None:
    """확정 뒤 도착한 무효는 지식 관계를 닫고, 다시 온 성립은 새로 엽니다(확정보다 늦은 회의 끝 관계)."""
    note = f"{APPROVED_MEETING}N01"
    before = int(_open_ledger_relations(server_sql))
    _resend(note, new_tsid().to_string(), "INVALIDATED")
    closed = wait_until(
        lambda: _open_ledger_relations(server_sql), lambda value: int(value) == before - 1
    )
    _resend(note, new_tsid().to_string(), "ASSERTED")
    reopened = wait_until(
        lambda: _open_ledger_relations(server_sql), lambda value: int(value) == before
    )
    assert (int(closed), int(reopened)) == (before - 1, before)
