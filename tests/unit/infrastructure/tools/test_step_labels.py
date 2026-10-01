"""도구 한 줄이 **끝난 뒤에도 참말**이어야 합니다.

`ToolFinished.summary` 가 조회 결과 덤프를 싣던 것을 걷으면서, 화면의 「단계」에 남는
글자는 `tool_call_start` 의 이 한 줄뿐이 되었습니다. 그런데 그 줄이 「…하는 중」이면
**체크 표시가 붙은 완료된 줄에 「검색 중」이 그대로 남습니다.**

지금 무엇이 도는지는 글자가 아니라 상태가 말합니다 — 도는 동안 web 이 그 줄에 빛을
지나가게 하고(`chat-shimmer`) 왼쪽 점이 돌다가, 끝나면 빛이 멈추고 점이 체크가 됩니다.
그래서 글자는 **시제 없는 이름**이어야 두 상태에서 다 맞습니다.
"""

import pytest

from heymoa.infrastructure.tools.github import (
    summarize_create_issue as summarize_github_create,
)
from heymoa.infrastructure.tools.github import (
    summarize_list_repos,
)
from heymoa.infrastructure.tools.github import (
    summarize_search_issues as summarize_github_search,
)
from heymoa.infrastructure.tools.linear.issues import (
    summarize_create_issue as summarize_linear_create,
)
from heymoa.infrastructure.tools.linear.issues import (
    summarize_search_issues as summarize_linear_search,
)
from heymoa.infrastructure.tools.linear.issues import (
    summarize_update_issue as summarize_linear_update,
)
from heymoa.infrastructure.tools.linear.options import (
    summarize_list_team_options,
    summarize_list_teams,
)
from heymoa.infrastructure.tools.notes import summarize_read
from heymoa.infrastructure.tools.project_knowledge import (
    summarize_read as summarize_knowledge_read,
)
from heymoa.infrastructure.tools.transcripts import summarize_search

ALL_LABELS = [
    summarize_search({"queries": ["배포"]}),
    summarize_search({}),
    summarize_read({"note": "N1"}),
    summarize_read({}),
    summarize_linear_search({"term": "APP-1"}),
    summarize_linear_search({}),
    summarize_list_teams({}),
    summarize_list_team_options({}),
    summarize_list_repos({}),
    summarize_github_search({"term": "버그"}),
    summarize_github_search({}),
    summarize_knowledge_read({"project": "P1"}),
    summarize_knowledge_read({"item": "K1"}),
]


@pytest.mark.parametrize("label", ALL_LABELS)
def test_시제를_안_쓴다(label: str) -> None:
    """「중」으로 끝나면 완료된 줄에서 거짓말이 됩니다."""
    assert not label.endswith("중"), label


@pytest.mark.parametrize("label", ALL_LABELS)
def test_비어_있지_않다(label: str) -> None:
    """비면 화면이 계약 이름(`linear.list_teams`)으로 떨어집니다."""
    assert label.strip()


def test_질의는_남긴다() -> None:
    """무엇을 찾았는지가 이 줄의 값입니다."""
    assert "배포" in summarize_search({"queries": ["배포"]})


def test_회의록_번호는_안_싣는다() -> None:
    """어느 회의록인지는 바로 아래 칩(`target`)이 이미 말합니다. 번호는 사람 말이 아닙니다."""
    assert "N1" not in summarize_read({"note": "N1"})


CARD_LABELS = [
    summarize_linear_create({"title": "배포 스크립트 수정"}),
    summarize_linear_create({}),
    summarize_linear_update({"issue_id": "i1", "title": "새 제목"}),
    summarize_github_create({"title": "빌드 실패"}),
    summarize_github_create({}),
]


@pytest.mark.parametrize("label", CARD_LABELS)
def test_승인_카드에_계약_이름이_안_샌다(label: str) -> None:
    """★ 이 줄은 「무엇을 승인하나」입니다. 사람에게 **동의를 구하는 자리**에
    `linear.create_issue` 같은 함수 이름이 서 있으면 안 됩니다."""
    assert "linear." not in label and "github." not in label, label
    assert "_" not in label, label


def test_승인_지식_읽기는_목록과_상세를_다른_줄로_말한다() -> None:
    """도구는 하나지만 화면의 줄은 하는 일대로입니다. 같은 줄이면 무엇을 읽는지 안 보입니다."""
    assert summarize_knowledge_read({"project": "P1"}) != summarize_knowledge_read({"item": "K1"})
