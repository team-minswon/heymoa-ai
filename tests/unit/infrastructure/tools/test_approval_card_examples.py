"""승인 카드 예시 ⇔ 빌더 출력. docs 의 `contracts/examples/approval-cards.json` 이 지금 빌더가 만드는 카드와 같은가.

server·web 은 같은 파일로 저장 왕복과 그리기를 시험합니다. 빌더를 고치면 이 시험이 깨지고, 파일을
`examples()` 출력으로 다시 써서 docs 에 올립니다.
"""

import re
from typing import Any

from heymoa.infrastructure.tools import default_catalog
from heymoa.infrastructure.tools.heymoa.cards import BEFORE, NAMED, summary_of
from tests.contracts import read_contract
from tests.factories.policies import RENDERING
from tests.unit.infrastructure.tools.test_heymoa_cards import CASES, NAMED_IDS

CATALOG = default_catalog(RENDERING)

TEAM = "5f0c7a2e-0000-4000-8000-000000000001"
MEMBER = "5f0c7a2e-0000-4000-8000-000000000002"
LABEL = "5f0c7a2e-0000-4000-8000-000000000003"
TODO = "5f0c7a2e-0000-4000-8000-000000000004"
DOING = "5f0c7a2e-0000-4000-8000-000000000005"
ISSUE = "5f0c7a2e-0000-4000-8000-000000000006"
LINEAR_NAMES = {TEAM: "App", MEMBER: "김민수", LABEL: "버그", TODO: "Todo", DOING: "In Progress"}

EXTERNAL: dict[str, tuple[dict[str, Any], Any, dict[str, str] | None]] = {
    "linear_create_issue": (
        {
            "team_id": TEAM,
            "title": "로그인 뒤 홈이 빈 화면",
            "description": "재현: 로그인 직후 탭 전환\n기대: 홈 목록이 보입니다",
            "assignee_id": MEMBER,
            "priority": 2,
            "label_ids": [LABEL],
            "due_date": "2026-10-20",
        },
        None,
        LINEAR_NAMES,
    ),
    "linear_update_issue": (
        {"issue_id": ISSUE, "state_id": DOING, "assignee_id": ""},
        {
            "identifier": "APP-12",
            "title": "로그인 뒤 홈이 빈 화면",
            "team": {"id": TEAM, "name": "App"},
            "assignee": {"id": MEMBER, "name": "김민수"},
            "state": {"id": TODO, "name": "Todo"},
            "labels": {"nodes": []},
            "priority": 0,
            "dueDate": None,
        },
        LINEAR_NAMES,
    ),
    "github_create_issue": (
        {
            "repo": "team-minswon/heymoa-web",
            "title": "승인 카드 그리기",
            "body": "카드 구조를 그립니다.",
        },
        None,
        None,
    ),
}

ID = re.compile(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-|\b[0-9A-HJKMNP-TV-Z]{13}\b")


def examples() -> list[dict[str, Any]]:
    """도구마다 가짜 이름으로 만든 카드입니다. 계약 이름 순서입니다."""
    calls = {
        **{name: (args, before, NAMED_IDS) for name, (args, before) in CASES.items()},
        **EXTERNAL,
    }
    out = []
    for model_name, (args, before, names) in calls.items():
        given = {**args, BEFORE: before, **({NAMED: names} if names is not None else {})}
        card = CATALOG.card_call(model_name, given)
        assert card is not None, model_name
        out.append(
            {"tool": CATALOG.contract_name(model_name), "card": card, "summary": summary_of(card)}
        )
    return sorted(out, key=lambda each: each["tool"])


def test_예시_파일은_빌더_출력과_같다() -> None:
    published: Any = read_contract("contracts/examples/approval-cards.json")
    assert published == examples()


def test_예시에_id_가_없다() -> None:
    assert ID.search(str(examples())) is None
