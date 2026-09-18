"""관계 사건이 heymoa-server 이력까지 가는가.

**여기서만 보이는 것이 있습니다.** 새 명제의 식별자를 언제 알 수 있는지, 사건 필드 이름이
server 와 같은지, 끝점 변화가 우리 lane 에서 사건으로 바뀌는지. 우리 픽스처로 재면 우리가
아는 모양만 통과합니다.

서버는 받아 적기만 합니다(테스트 계약). 그래서 여기서 판정할 수 있는 것은 **사건이 쌓이는가**
까지이고, 어느 관계가 옳은가는 합성 판정과 사람 라벨이 봅니다.
"""

import time
from collections.abc import Callable

import pytest

pytestmark = [pytest.mark.e2e, pytest.mark.pair]

NOTE = "0K9GVJT2C4N01"
EVENTS = f"SELECT type FROM relation_events WHERE note_id='{NOTE}' ORDER BY id"


def _wait(read: Callable[[], str], expected: str, *, seconds: int = 60) -> str:
    deadline = time.monotonic() + seconds
    seen = ""
    while time.monotonic() < deadline:
        seen = read()
        if expected in seen:
            return seen
        time.sleep(1)
    return seen


def test_직전_배치의_명제가_관계로_이어져_이력에_쌓입니다(
    seeded: None, say: Callable[[str], None], server_sql: Callable[[str], str]
) -> None:
    """할 일과 결정이 한 배치에 서고, **다음 cycle** 이 그 둘을 이어 `ASSERTED` 를 남깁니다.

    새 명제는 server 가 적용한 뒤에야 식별자를 갖습니다. 그래서 명제가 선 것을 보고 나서
    다음 발화를 넣습니다 — 한 배치에 몰아 넣으면 도착을 볼 cycle 이 오지 않습니다.
    """
    say("QA는 제가 할게요")
    _wait(lambda: server_sql("SELECT count(*) FROM proposals WHERE kind='ACTION_ITEM'"), "1")
    say("일정은 그대로 갑니다")

    seen = _wait(lambda: server_sql(EVENTS), "ASSERTED")

    assert "ASSERTED" in seen


def test_관계는_실제로_적용된_명제를_끝점으로_씁니다(
    seeded: None, server_sql: Callable[[str], str]
) -> None:
    """끝점 검증이 없는 계약이라, 명제 원장과 대조하는 것은 이 검사뿐입니다.

    `proposals.id` 는 판마다 다른 행이고 명제의 정체성은 `proposal_id` 입니다. 관계는
    정체성에 걸립니다(D1) — 행 id 로 대조하면 맞는 코드가 틀린 것으로 보입니다.
    """
    unknown = server_sql(
        "SELECT count(*) FROM relation_events e "
        "WHERE NOT EXISTS (SELECT 1 FROM proposals p WHERE p.proposal_id = e.source_proposal_id) "
        "OR NOT EXISTS (SELECT 1 FROM proposals p WHERE p.proposal_id = e.target_proposal_id)"
    )

    assert unknown == "0"


def test_무효는_철회된_끝점에_걸린_관계에만_생깁니다(
    seeded: None, say: Callable[[str], None], server_sql: Callable[[str], str]
) -> None:
    """끝점 변화는 그 명제에 직접 걸린 관계만 건드립니다(D2). 이웃의 이웃으로 번지지 않습니다.

    어느 명제가 닫힐지는 이 짝의 모델이 정합니다. 그래서 "무효가 생겼다" 가 아니라
    **"무효가 생겼다면 그 끝점이 닫혀 있다"** 를 봅니다 — 어느 쪽이 닫혀도 참이어야 합니다.
    """
    say("앞의 결정은 취소합니다")
    _wait(lambda: server_sql("SELECT count(*) FROM proposals WHERE status='CLOSED'"), "1")

    stray = server_sql(
        "SELECT count(*) FROM relation_events e WHERE e.type='INVALIDATED' AND NOT EXISTS ("
        "SELECT 1 FROM proposals p WHERE p.status='CLOSED' "
        "AND p.proposal_id IN (e.source_proposal_id, e.target_proposal_id))"
    )

    assert stray == "0"


def test_무효가_돼도_이력은_남습니다(seeded: None, server_sql: Callable[[str], str]) -> None:
    """이력은 추가만 합니다. 무효가 된 관계의 제안 사건이 사라지면 안 됩니다."""
    assert server_sql("SELECT count(*) FROM relation_events WHERE type='ASSERTED'") != "0"
