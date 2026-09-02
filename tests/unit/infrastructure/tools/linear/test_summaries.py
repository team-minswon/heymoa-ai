"""승인 카드 한 줄. **사용자가 무엇을 승인하는지 여기서만 봅니다.**

`summarize`의 출력은 마스킹을 안 거치고 `interrupt()` payload로 그대로 카드가 됩니다.
그래서 UUID인 `issue_id`·`assignee_id` 대신 바뀌는 필드 이름을 보여줘야 합니다.

**받는 인자는 모델이 만든 검증 전 JSON입니다.** 타입을 가정하면 승인 대신 턴이 죽습니다.
"""

import re

import pytest
from langchain_core.messages.tool import ToolCall

from heymoa.infrastructure.tools import default_catalog
from tests.factories.policies import RENDERING

CATALOG = default_catalog(RENDERING)

UUID_PATTERN = re.compile(
    r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}"
)


def _summarize(call: ToolCall) -> str:
    """승인 노드와 같은 규칙입니다. 못 만들면 도구 이름으로 갈음합니다."""
    return CATALOG.summarize_call(call["name"], call["args"]) or CATALOG.contract_name(call["name"])


def test_update_issue_승인_카드가_바뀌는_필드를_보여준다() -> None:
    """`linear_update_issue`는 `title`도 `term`도 없어서 예전 `summarize`는
    `linear.update_issue`만 찍었습니다 — 사용자가 무엇을 승인하는지 몰랐습니다.

    **`summarize`의 출력은 `_redact_ids`를 안 거치고** `interrupt()` payload로 그대로
    승인 카드가 됩니다 — 그래서 UUID인 `issue_id`·`assignee_id` 대신 바뀌는 필드
    이름만 보여줘야 합니다.
    """
    call = ToolCall(
        name="linear_update_issue",
        id="c1",
        args={
            "issue_id": "d64901ac-1111-4a2b-8c3d-000000000001",
            "assignee_id": "d64901ac-1111-4a2b-8c3d-000000000002",
            "label_ids": ["L1", "L2"],
        },
    )

    summary = _summarize(call)

    assert "담당자" in summary
    assert "라벨" in summary
    assert "우선순위" not in summary, "안 바뀌는 필드는 카드에 나오면 안 됩니다"
    assert not UUID_PATTERN.search(summary), f"카드에 UUID가 남았습니다: {summary}"


def test_update_issue_승인_카드가_지우는_변경도_보여준다() -> None:
    """`priority=0`은 "우선순위를 지워라", `label_ids=[]`는 "라벨을 전부 지워라"입니다.
    진위 판정으로 고르면 지우는 승인이 카드에서 사라집니다."""
    call = ToolCall(
        name="linear_update_issue",
        id="c1",
        args={"issue_id": "x", "priority": 0, "label_ids": []},
    )

    summary = _summarize(call)

    assert "우선순위" in summary
    assert "라벨" in summary


def test_update_issue_승인_카드가_우선순위_유지는_안_보여준다() -> None:
    """`priority=-1`은 "그대로 둠" sentinel입니다. 다른 필드(`label_ids`)가 바뀌어도
    우선순위 자체는 안 바뀌었으니 카드에 나오면 안 됩니다."""
    call = ToolCall(
        name="linear_update_issue",
        id="c1",
        args={"issue_id": "x", "priority": -1, "label_ids": ["L1"]},
    )

    summary = _summarize(call)

    assert "우선순위" not in summary, "sentinel(-1)인데 변경 필드로 나왔습니다"
    assert "라벨" in summary


def test_update_issue_승인_카드가_담당자_지우기도_보여준다() -> None:
    """`assignee_id=""`은 담당자를 지우라는 요청입니다. 진위 판정을 쓰면 빈 문자열이
    거짓이라 카드에서 사라집니다."""
    call = ToolCall(
        name="linear_update_issue",
        id="c1",
        args={"issue_id": "x", "assignee_id": ""},
    )

    summary = _summarize(call)

    assert "담당자" in summary


def test_update_issue_승인_카드가_마감일_지우기도_보여준다() -> None:
    call = ToolCall(
        name="linear_update_issue",
        id="c1",
        args={"issue_id": "x", "due_date": ""},
    )

    summary = _summarize(call)

    assert "마감일" in summary


def test_update_issue_승인_카드가_프로젝트_지우기도_보여준다() -> None:
    call = ToolCall(
        name="linear_update_issue",
        id="c1",
        args={"issue_id": "x", "project_id": ""},
    )

    summary = _summarize(call)

    assert "프로젝트" in summary


def test_update_issue_승인_카드가_담당자_마감일_프로젝트_유지는_안_보여준다() -> None:
    """안 넘긴 값(`None`)은 "그대로 둠"이라 카드에 나오면 안 됩니다."""
    call = ToolCall(
        name="linear_update_issue",
        id="c1",
        args={
            "issue_id": "x",
            "assignee_id": None,
            "due_date": None,
            "project_id": None,
            "label_ids": ["L1"],
        },
    )

    summary = _summarize(call)

    assert "담당자" not in summary
    assert "마감일" not in summary
    assert "프로젝트" not in summary
    assert "라벨" in summary


def test_생성_카드는_여전히_제목을_보여준다() -> None:
    """수정 분기가 나머지 도구의 요약을 바꾸면 안 됩니다."""
    call = ToolCall(name="linear_create_issue", id="c1", args={"title": "배포 스크립트 수정"})

    assert _summarize(call) == "Linear 이슈 만들기 · 배포 스크립트 수정"


def test_create_issue_승인_카드가_담당자_우선순위도_보여준다() -> None:
    """생성도 담당자·우선순위·라벨·마감일·상태를 지정할 수 있는데, 예전 `summarize`는
    제목만 찍는 분기로 떨어져서 사용자가 못 본 담당자·우선순위를 승인했습니다.

    카드에는 제목도 그대로 남아야 하고(생성에서 가장 쓸모 있는 식별자), id 값은
    한 글자도 실리면 안 됩니다.
    """
    call = ToolCall(
        name="linear_create_issue",
        id="c1",
        args={
            "team_id": "d64901ac-1111-4a2b-8c3d-000000000001",
            "title": "배포 스크립트 수정",
            "assignee_id": "d64901ac-1111-4a2b-8c3d-000000000002",
            "priority": 2,
        },
    )

    summary = _summarize(call)

    assert "배포 스크립트 수정" in summary
    assert "담당자" in summary
    assert "우선순위" in summary
    assert "라벨" not in summary, "안 지정한 필드는 카드에 나오면 안 됩니다"
    assert not UUID_PATTERN.search(summary), f"카드에 id가 남았습니다: {summary}"


def test_create_issue_승인_카드가_우선순위_sentinel은_안_보여준다() -> None:
    """`-1`은 생성에서도 "지정 안 함" sentinel입니다. 진위 판정만 쓰면 `-1`이
    참이라 카드에 잘못 나옵니다."""
    call = ToolCall(
        name="linear_create_issue",
        id="c1",
        args={"title": "제목", "priority": -1},
    )

    assert "우선순위" not in _summarize(call)


def test_카드가_문자열이_아닌_제목도_보여준다() -> None:
    """`summarize`는 **JSON schema 검증 전에** 돕니다. 모델이 `title`을 객체로 보내면
    문자열을 가정한 코드가 `TypeError`를 내고, 이 함수는 도구 경계 밖이라 승인 카드
    대신 턴이 `INTERNAL`로 죽었습니다."""
    call = ToolCall(name="linear_create_issue", id="c1", args={"title": {"text": "제목"}})

    summary = _summarize(call)

    assert "제목" in summary, f"제목을 통째로 잃었습니다: {summary}"


@pytest.mark.parametrize("priority", ["2", 2.0])
def test_카드가_타입이_다른_우선순위도_보여준다(priority: object) -> None:
    """Pydantic이 `"2"`·`2.0`을 `2`로 바꿔서 Linear에는 우선순위 2가 나갑니다.
    카드가 파이썬 타입으로 판정하면(`isinstance(value, int)`) 그 변경을 안 보여준 채
    사용자가 승인하게 됩니다 — 카드와 실제로 나가는 요청이 어긋나면 안 됩니다."""
    call = ToolCall(
        name="linear_create_issue", id="c1", args={"title": "제목", "priority": priority}
    )

    assert "우선순위" in _summarize(call)


HOSTILE_ARGS: tuple[object, ...] = (
    None,
    [],
    "문자열",
    {"title": {"text": "제목"}},
    {"title": ["가", "나"]},
    {"title": 12345},
    {"title": "제목", "priority": "2"},
    {"title": "제목", "priority": 2.0},
    {"priority": {"값": 1}},
    {"label_ids": {}},
    {"state_id": []},
    {"due_date": 20260803},
    {"title": "가" * 500},
    {"title": "여러\n줄\n제목"},
)
"""모델이 실제로 낼 수 있는 인자 모양들입니다. 검증이 아직 안 돌아서 무엇이든 옵니다."""


@pytest.mark.parametrize("name", ["linear_create_issue", "linear_update_issue", "github_x"])
@pytest.mark.parametrize("args", HOSTILE_ARGS)
def test_카드_요약은_어떤_인자에도_한_줄_문자열이다(name: str, args: object) -> None:
    """**성질로 겁니다.** 타입 하나씩 막으면 다음 회차에 다음 타입이 나옵니다
    (`title`이 3회차, `priority`가 5회차였습니다). 예외가 새면 승인 카드 대신 턴이
    죽으므로, 여기서 error로 끝나는 것 자체가 그 사고입니다.
    """
    call = ToolCall(name=name, id="c1", args=args)  # type: ignore[typeddict-item]

    summary = _summarize(call)

    assert isinstance(summary, str) and "\n" not in summary and len(summary) < 200, (
        f"카드 한 줄이 아닙니다: {summary!r}"
    )
