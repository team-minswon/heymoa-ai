"""이슈 도구가 GraphQL로 실제로 무엇을 보내는가.

생성과 수정이 정반대 규약(`null`을 보낸다 vs 키를 뺀다)을 써서, 반환 문자열만 봐서는
둘의 차이를 못 잡습니다.
"""

import json
from typing import Any
from uuid import UUID

import httpx

from heymoa.infrastructure.tools.linear.issues import (
    build_create_issue,
    build_search_issues,
    build_update_issue,
)
from heymoa.infrastructure.tools.linear.options import build_list_teams
from tests.factories.chat import token_for
from tests.unit.infrastructure.tools.harness import replies as _replies
from tests.unit.infrastructure.tools.harness import run as _run
from tests.unit.infrastructure.tools.linear.bodies import (
    CREATE_BODY,
    ISSUE_BY_ID_BODY,
    SEARCH_BODY,
    UPDATE_BODY,
)

TOKEN = token_for("linear")

# ── 검색: UUID와 현재 라벨을 준다 ─────────────────────────────────────


async def test_검색이_uuid와_현재_라벨을_같이_돌려준다() -> None:
    """**`issueUpdate(id:)`가 UUID를 받는지 identifier를 받는지 스키마가 안 알려줍니다.**

    확실한 쪽(UUID)을 확보해 둡니다. 라벨은 `labelIds`가 교체 시맨틱이라 모델이 합칠
    재료로 필요합니다 — 현재 라벨을 모르면 새 라벨만 보내서 기존 라벨이 지워집니다.
    """
    result = await _run(build_search_issues, _replies(SEARCH_BODY, []), term="루프백")

    assert "6deed810-feda-4d43-aca7-dfcdabb4d400" in result.text
    assert "APP-249" in result.text
    # 라벨의 id 자체가 나와야 합니다 — `labelIds`는 교체 시맨틱이라 모델이 이 id를
    # 그대로 재전송해야 기존 라벨이 안 지워집니다. 이름만 있고 id가 빠지는 회귀를 잡습니다.
    assert "heymoa-ai · id: L1" in result.text


async def test_라벨이_없으면_없음으로_적는다() -> None:
    """빈 목록을 그냥 빼면 모델이 "못 읽은 것"과 "없는 것"을 구분하지 못합니다."""
    body = json.loads(json.dumps(SEARCH_BODY))
    body["data"]["issueSearch"]["nodes"][0]["labels"] = {"nodes": []}

    result = await _run(build_search_issues, _replies(body, []), term="루프백")

    assert "라벨: 없음" in result.text


async def test_라벨을_이름과_id로_나눠_적는다() -> None:
    """**이름과 id를 붙여 쓰면 안 됩니다.** SSE 요약은 UUID를 지운 사본이라,
    `이름(id: <uuid>)`처럼 붙이면 지우는 정규식이 이름째로 삼킵니다.

    지우고도 이름이 남는지는 `agent/chatbot/test_stream_events.py`가 봅니다.
    """
    label_id = "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"
    body = json.loads(json.dumps(SEARCH_BODY))
    body["data"]["issueSearch"]["nodes"][0]["labels"] = {
        "nodes": [{"id": label_id, "name": "heymoa-ai"}]
    }

    result = await _run(build_search_issues, _replies(body, []), term="루프백")

    assert "라벨: heymoa-ai · id:" in result.text


async def test_라벨이_더_있으면_검색이_잘렸다고_알린다() -> None:
    """**`labelIds`는 교체 시맨틱입니다.** 21번째 라벨이 목록에서 빠진 줄 모르는 모델은
    보여준 20개에 새 것 하나를 더해 보내고, 21번째는 그대로 지워집니다. 잘렸다는 사실을
    모델이 읽는 본문에 실어야만 그 파괴적 교체를 막을 수 있습니다."""
    sent: list[dict[str, Any]] = []
    body = json.loads(json.dumps(SEARCH_BODY))
    body["data"]["issueSearch"]["nodes"][0]["labels"]["pageInfo"] = {"hasNextPage": True}

    result = await _run(build_search_issues, _replies(body, sent), term="루프백")

    # 대역이 `pageInfo`를 지어내 줘도, 쿼리가 그걸 안 물으면 실제로는 영영 안 옵니다.
    assert "pageInfo { hasNextPage }" in sent[0]["query"]
    assert "label_ids를 절대 보내지 마세요" in result.text, f"잘림이 안 보입니다: {result.text}"


async def test_라벨_컨테이너가_깨져도_실패로_돌아온다() -> None:
    """`labels.nodes`가 아니라 **`labels` 자체**가 틀린 경우입니다.

    `{"labels": ["upstream error"]}`는 리스트에 `.get("nodes")`를 걸어서
    `AttributeError`를 냅니다. `nodes` 항목만 검사하던 코드는 여기까지 못 왔습니다 —
    중간 컨테이너도 `as_dict()` 경계를 지나야 합니다.
    """
    body = json.loads(json.dumps(SEARCH_BODY))
    body["data"]["issueSearch"]["nodes"][0]["labels"] = ["upstream error"]

    result = await _run(build_search_issues, _replies(body, []), term="루프백")

    assert result.failed


async def test_틀린_라벨_컨테이너를_라벨_없음으로_안_적는다() -> None:
    """**틀린 모양과 비어 있는 것이 같아 보이면 안 됩니다.**

    `or []`로 넘기던 코드는 `{"labels": ""}`를 빈 목록으로 바꿔서 `라벨: 없음`이라고
    적었습니다. 모델은 그 이슈에 라벨이 없다고 믿고 `label_ids`를 새로 보내며, 실제로
    달려 있던 라벨이 교체로 지워집니다.
    """
    body = json.loads(json.dumps(SEARCH_BODY))
    body["data"]["issueSearch"]["nodes"][0]["labels"] = ""

    result = await _run(build_search_issues, _replies(body, []), term="루프백")

    assert result.failed, f"틀린 모양이 빈 라벨로 둔갑했습니다: {result.text}"


async def test_상태_모양이_틀려도_실패로_돌아온다() -> None:
    """검증자가 아직 안 걸어둔 자리도 도구 밖으로 안 새야 합니다.

    `state`가 `{"name": ...}`이 아니라 문자열이면 `n['state']['name']`이 `TypeError`를
    냅니다. 이 자리를 `as_dict()`로 감싼 적은 없습니다 — 그래도 실패로 돌아오는 것이
    `_linear_tool` 경계가 주는 보장입니다.
    """
    body = json.loads(json.dumps(SEARCH_BODY))
    body["data"]["issueSearch"]["nodes"][0]["state"] = "In Progress"

    result = await _run(build_search_issues, _replies(body, []), term="루프백")

    assert result.failed


async def test_식별자_조회의_이슈_모양이_틀려도_실패로_돌아온다() -> None:
    """`issue`가 객체가 아니면 `_issue_line`의 `n['identifier']`가 터집니다."""
    result = await _run(
        build_search_issues,
        _replies({"data": {"issue": ["upstream error"]}}, []),
        term="APP-249",
    )

    assert result.failed


async def test_팀_컨테이너가_깨져도_실패로_돌아온다() -> None:
    """`teams`가 객체가 아닌 경우입니다. `nodes`까지 가기 전에 걸려야 합니다."""
    result = await _run(build_list_teams, _replies({"data": {"teams": "upstream error"}}, []))

    assert result.failed


async def test_라벨_nodes가_깨져도_실패로_돌아온다() -> None:
    """Linear(또는 프록시)가 200과 함께 `labels.nodes`에 딕셔너리가 아닌 항목을
    섞어 주면 `_label_text`의 `n['name']`이 `TypeError`를 냅니다. 렌더링이 `_query`의
    `try` 밖에 있던 예전 코드는 이걸 그대로 올려서 `ToolNode`가 다시 던지고 SSE
    스트림 전체가 죽었습니다. 실패한 `ToolResult`로 돌아와야 턴이 안 죽습니다."""
    body = json.loads(json.dumps(SEARCH_BODY))
    body["data"]["issueSearch"]["nodes"][0]["labels"] = {"nodes": ["upstream error"]}

    result = await _run(build_search_issues, _replies(body, []), term="루프백")

    assert result.failed


async def test_라벨이_다_나오면_경고를_안_붙인다() -> None:
    """`hasNextPage`가 거짓인 평상시에는 경고가 없어야 합니다. 늘 붙으면 모델이 라벨을
    영영 못 고칩니다."""
    result = await _run(build_search_issues, _replies(SEARCH_BODY, []), term="루프백")

    assert "[경고]" not in result.text


async def test_식별자로_검색하면_그_이슈를_정확히_찾는다() -> None:
    """`APP-249`처럼 팀 키-숫자 식별자 모양이면 제목 검색이 아니라 `issue(id:)`로
    바로 찾아야 합니다. 제목 검색은 identifier를 매칭 대상으로 안 봐서 있는 이슈를
    없다고 답하는 문제가 있었습니다."""
    sent: list[dict[str, Any]] = []

    result = await _run(build_search_issues, _replies(ISSUE_BY_ID_BODY, sent), term="APP-249")

    assert len(sent) == 1
    assert "issueSearch" not in sent[0]["query"]
    assert sent[0]["variables"] == {"id": "APP-249"}
    assert "6deed810-feda-4d43-aca7-dfcdabb4d400" in result.text
    # 라벨의 id 자체가 나와야 합니다 — `labelIds`는 교체 시맨틱이라 모델이 이 id를
    # 그대로 재전송해야 기존 라벨이 안 지워집니다. 이름만 있고 id가 빠지는 회귀를 잡습니다.
    assert "id: L1" in result.text


async def test_식별자_조회도_라벨_잘림을_알린다() -> None:
    """**두 쿼리가 같은 `labels(first: 20)`를 씁니다.** 제목 검색만 고치면 식별자로
    들어온 이슈에서는 라벨이 그대로 지워집니다."""
    sent: list[dict[str, Any]] = []
    body = json.loads(json.dumps(ISSUE_BY_ID_BODY))
    body["data"]["issue"]["labels"]["pageInfo"] = {"hasNextPage": True}

    result = await _run(build_search_issues, _replies(body, sent), term="APP-249")

    assert "pageInfo { hasNextPage }" in sent[0]["query"]
    assert "label_ids를 절대 보내지 마세요" in result.text, f"잘림이 안 보입니다: {result.text}"


async def test_제목_모양_검색어는_여전히_제목_검색을_쓴다() -> None:
    """식별자 모양이 아니면 기존 제목 검색 경로가 그대로 돌아야 합니다."""
    sent: list[dict[str, Any]] = []

    await _run(build_search_issues, _replies(SEARCH_BODY, sent), term="루프백")

    assert "issueSearch" in sent[0]["query"]


async def test_없는_식별자는_실패로_돌아온다() -> None:
    """`issue(id:)`는 non-null이라 없는 이슈는 값이 아니라 GraphQL `errors`로 옵니다.
    그 원문을 그대로 보여주지 않고 "못 찾았다"로 통일해서 돌려줘야 합니다."""
    body = {"errors": [{"message": "Entity not found"}], "data": None}

    result = await _run(build_search_issues, _replies(body, []), term="APP-999")

    assert result.failed
    assert "찾지 못했습니다" in result.text
    assert "Entity not found" not in result.text


async def test_없는_이슈가_아닌_graphql_오류는_원문이_나온다() -> None:
    """**`errors`를 전부 "못 찾았다"로 바꾸면 안 됩니다.** 쿼리가 깨져서 온
    `Argument Validation Error`가 "그 이슈가 없습니다"로 보이면, 사용자는 멀쩡한 이슈를
    없다고 듣고 우리는 진짜 원인을 잃습니다. 분류가 안 되는 것은 그대로 내보냅니다."""
    body = {"errors": [{"message": "Argument Validation Error"}], "data": None}

    result = await _run(build_search_issues, _replies(body, []), term="APP-249")

    assert result.failed
    assert "Argument Validation Error" in result.text, f"원인이 사라졌습니다: {result.text}"


async def test_식별자_조회의_401은_못_찾음으로_안_둔갑한다() -> None:
    """**GraphQL `errors`만 "못 찾았다"로 바꿉니다.** HTTP 실패까지 같이 삼키면
    만료된 연동이 "그 이슈가 없다"로 보여서 사용자가 영영 원인을 못 찾습니다."""
    result = await _run(
        build_search_issues,
        lambda _: httpx.Response(401, json={"message": "Unauthorized"}),
        term="APP-249",
    )

    assert result.failed
    assert "다시 연결" in result.text, f"401이 못 찾음으로 둔갑했습니다: {result.text}"


# ── 생성: 안 준 값을 null로 보낸다 ────────────────────────────────────


async def test_생성이_지정한_필드를_전부_싣는다() -> None:
    sent: list[dict[str, Any]] = []

    await _run(
        build_create_issue,
        _replies(CREATE_BODY, sent),
        team_id="T1",
        title="제목",
        assignee_id="U1",
        priority=2,
        label_ids=["L1", "L2"],
        due_date="2026-08-03",
        state_id="S1",
    )

    assert sent[0]["variables"] | {"id": None} == {
        "id": None,
        "teamId": "T1",
        "projectId": None,
        "title": "제목",
        "description": "",
        "assigneeId": "U1",
        "priority": 2,
        "labelIds": ["L1", "L2"],
        "stateId": "S1",
        "dueDate": "2026-08-03",
    }


async def test_생성이_같은_요청에_같은_id를_싣는다() -> None:
    """**Linear의 `id`를 우리가 정합니다.** 재시도가 이슈를 두 번 만들지 않게 하는 유일한 장치입니다.

    승인을 받고 도구를 부른 뒤 응답을 놓치면 모델이 같은 인자로 다시 부릅니다.
    """
    sent: list[dict[str, Any]] = []
    args = {"team_id": "T1", "title": "제목", "replay_key": "같은-요청"}

    await _run(build_create_issue, _replies(CREATE_BODY, sent), **args)
    await _run(build_create_issue, _replies(CREATE_BODY, sent), **args)

    assert sent[0]["variables"]["id"] == sent[1]["variables"]["id"]


async def test_생성이_버전_4인_id를_싣는다() -> None:
    """**Linear는 버전 4만 UUID로 봅니다.** 다른 버전은 형식이 완전해도 거절합니다.

    운영에서 생성 8건 중 7건이 `id must be a UUID`로 거절됐습니다. 보내던 값은
    8-4-4-4-12 hex를 다 갖춘 uuid5였고, 버전 자리 하나만 달랐습니다.
    """
    sent: list[dict[str, Any]] = []

    await _run(build_create_issue, _replies(CREATE_BODY, sent), team_id="T1", title="제목")

    assert UUID(sent[0]["variables"]["id"]).version == 4


async def test_생성이_라벨을_안_주면_키째로_뺀다() -> None:
    """**`labelIds`만 `null`을 못 받습니다.** 다른 다섯 필드와 규약이 다릅니다.

    운영에서 확인한 응답이 `labelIds should not be null`이었습니다. 라벨을 안 붙이는
    평범한 생성이 전부 여기서 막힙니다.
    """
    sent: list[dict[str, Any]] = []

    await _run(build_create_issue, _replies(CREATE_BODY, sent), team_id="T1", title="제목")

    assert "labelIds" not in sent[0]["variables"]


async def test_생성이_범위_밖_우선순위를_거부한다() -> None:
    """`update_issue`와 같은 규칙입니다 — `-1`은 "지정 안 함"으로 봐주지만, `9`처럼
    `0~4` 밖인 값은 HTTP 호출 전에 거부해야 합니다.

    `update_issue`가 이미 배운 "`-1`은 우선순위를 안 건드린다"를 모델이 `create_issue`에도
    그대로 옮겨 쓸 수 있어서, `-1`은 통과시키고 그 밖의 범위 밖 값만 걸러야 합니다.
    """
    sent: list[dict[str, Any]] = []

    result = await _run(
        build_create_issue,
        _replies(CREATE_BODY, sent),
        team_id="T1",
        title="제목",
        priority=9,
    )

    assert sent == [], "잘못된 값인데 HTTP가 나갔습니다 — 나머지 필드만 반영됩니다"
    assert result.failed


async def test_생성이_sentinel_우선순위를_통과시킨다() -> None:
    """`-1`은 "지정하지 않음"이라 `0`과 같이 `null`로 나가야 합니다. 거부하면
    수정 도구의 관습을 그대로 쓴 모델이 생성에서 막힙니다."""
    sent: list[dict[str, Any]] = []

    result = await _run(
        build_create_issue,
        _replies(CREATE_BODY, sent),
        team_id="T1",
        title="제목",
        priority=-1,
    )

    assert not result.failed
    assert sent[0]["variables"]["priority"] is None


async def test_안_준_값은_빈_문자열이_아니라_null로_나간다() -> None:
    """**빈 문자열을 그대로 보내면 Linear가 없는 대상으로 읽고 거절합니다.**

    `project_id`에서 이미 밟은 함정입니다. 새로 더한 다섯 인자가 같은 함정을 반복하지
    않는지 봅니다. `priority`는 0이 "없음"이라 0도 `null`로 보냅니다.

    `labelIds`는 여기 없습니다. 그것만 `null`도 못 받아서 키째로 빠지고,
    `test_생성이_라벨을_안_주면_키째로_뺀다`가 따로 봅니다.
    """
    sent: list[dict[str, Any]] = []

    await _run(build_create_issue, _replies(CREATE_BODY, sent), team_id="T1", title="제목")

    variables = sent[0]["variables"]
    for key in ("projectId", "assigneeId", "priority", "stateId", "dueDate"):
        assert variables[key] is None, f"{key}가 빈 값으로 나갑니다"


# ── 수정: 안 준 값은 키째로 뺀다 ──────────────────────────────────────


async def test_수정이_안_준_필드를_아예_안_보낸다() -> None:
    """**생성과 정반대입니다.** `null`을 보내면 Linear가 "지워라"로 읽습니다.

    담당자만 붙이려는 요청에 `projectId: null`이 실리면 이슈가 프로젝트에서 떨어집니다.
    GraphQL은 변수에 값을 안 주면 입력 객체에서 그 필드를 아예 뺍니다 — 그래서 `None`을
    넣는 게 아니라 **키를 안 넣습니다.**
    """
    sent: list[dict[str, Any]] = []

    await _run(
        build_update_issue,
        _replies(UPDATE_BODY, sent),
        issue_id="6deed810",
        assignee_id="U1",
    )

    assert sent[0]["variables"] == {"id": "6deed810", "assigneeId": "U1"}


async def test_수정이_준_필드는_전부_싣는다() -> None:
    sent: list[dict[str, Any]] = []

    await _run(
        build_update_issue,
        _replies(UPDATE_BODY, sent),
        issue_id="6deed810",
        assignee_id="U1",
        priority=2,
        label_ids=["L1", "L2"],
        state_id="S1",
        due_date="2026-08-03",
        project_id="P1",
    )

    assert sent[0]["variables"] == {
        "id": "6deed810",
        "assigneeId": "U1",
        "priority": 2,
        "labelIds": ["L1", "L2"],
        "stateId": "S1",
        "dueDate": "2026-08-03",
        "projectId": "P1",
    }


async def test_수정이_우선순위_없음도_보낸다() -> None:
    """`priority=0`은 "없음"으로 지우라는 값입니다. 진위 판정이면 0이 빠지고
    변경이 조용히 사라집니다."""
    sent: list[dict[str, Any]] = []

    await _run(build_update_issue, _replies(UPDATE_BODY, sent), issue_id="6deed810", priority=0)

    assert sent[0]["variables"] == {"id": "6deed810", "priority": 0}


async def test_수정이_빈_라벨도_보낸다() -> None:
    """`label_ids=[]`는 라벨을 전부 지우라는 값입니다. 진위 판정이면 빈 리스트가
    빠지고 라벨 제거가 조용히 사라집니다."""
    sent: list[dict[str, Any]] = []

    await _run(build_update_issue, _replies(UPDATE_BODY, sent), issue_id="6deed810", label_ids=[])

    assert sent[0]["variables"] == {"id": "6deed810", "labelIds": []}


async def test_수정이_담당자_지우기를_null로_보낸다() -> None:
    """`assignee_id=""`는 담당자를 없애 달라는 요청입니다. `priority`·`label_ids`와
    같은 자리에서 진위 판정을 쓰면 빈 문자열이 "안 넘김"과 같아져서 지우는 요청이
    조용히 사라지고 담당자가 그대로 남습니다."""
    sent: list[dict[str, Any]] = []

    await _run(build_update_issue, _replies(UPDATE_BODY, sent), issue_id="6deed810", assignee_id="")

    assert sent[0]["variables"] == {"id": "6deed810", "assigneeId": None}


async def test_수정이_마감일_지우기를_null로_보낸다() -> None:
    """`due_date=""`는 마감일을 없애 달라는 요청입니다."""
    sent: list[dict[str, Any]] = []

    await _run(build_update_issue, _replies(UPDATE_BODY, sent), issue_id="6deed810", due_date="")

    assert sent[0]["variables"] == {"id": "6deed810", "dueDate": None}


async def test_수정이_프로젝트_지우기를_null로_보낸다() -> None:
    """`project_id=""`는 프로젝트에서 빼 달라는 요청입니다."""
    sent: list[dict[str, Any]] = []

    await _run(build_update_issue, _replies(UPDATE_BODY, sent), issue_id="6deed810", project_id="")

    assert sent[0]["variables"] == {"id": "6deed810", "projectId": None}


async def test_수정이_안_넘긴_담당자_마감일_프로젝트는_변수에서_뺀다() -> None:
    """안 넘기면(기본값 `None`) 그대로 둡니다 — 키 자체가 변수에서 빠져야 합니다.
    `assignee_id`·`due_date`·`project_id`를 `""` 기본값으로 되돌리는 회귀를 잡습니다."""
    sent: list[dict[str, Any]] = []

    await _run(build_update_issue, _replies(UPDATE_BODY, sent), issue_id="6deed810", priority=2)

    variables = sent[0]["variables"]
    for key in ("assigneeId", "dueDate", "projectId"):
        assert key not in variables, f"안 넘긴 {key}가 변수에 실렸습니다: {variables}"


async def test_바꿀_게_없으면_호출하지_않는다() -> None:
    """빈 `issueUpdate`는 Linear에 왕복만 하고 아무것도 안 바꿉니다. 승인까지 받은 뒤라
    사용자에게는 "됐다"로 보입니다."""
    sent: list[dict[str, Any]] = []

    result = await _run(build_update_issue, _replies(UPDATE_BODY, sent), issue_id="6deed810")

    assert sent == []
    assert "바꿀 내용" in result.text


async def test_수정이_범위_밖_우선순위를_거부한다() -> None:
    """`priority=5`처럼 `0~4` 밖의 값은 조용히 버리면 안 됩니다.

    예전엔 `0 <= priority <= 4`만 걸러서 통과시켰더니, 같이 온 `assignee_id`만
    반영되고 잘못된 `priority`는 그냥 무시된 채 도구가 성공 메시지를 돌려줬습니다.
    이제는 HTTP 호출 전에 실패로 돌려서 아무것도 부분 적용되지 않아야 합니다.
    """
    sent: list[dict[str, Any]] = []

    result = await _run(
        build_update_issue,
        _replies(UPDATE_BODY, sent),
        issue_id="6deed810",
        assignee_id="U1",
        priority=5,
    )

    assert sent == [], "잘못된 값인데 담당자만 반영됐습니다"
    assert result.failed


async def test_수정이_빈_결과를_실패로_돌린다() -> None:
    """`errors` 없이 `issue`가 비는 경우입니다. 성공으로 나가면 `_finished`가
    성공으로 셉니다."""
    result = await _run(
        build_update_issue,
        _replies({"data": {"issueUpdate": {"issue": None}}}, []),
        issue_id="6deed810",
        assignee_id="U1",
    )

    assert result.failed


async def test_수정_응답의_issueUpdate가_깨져도_실패로_돌아온다() -> None:
    """**승인까지 받은 쓰기 뒤에 턴이 죽던 자리입니다.**

    `issueUpdate`가 객체가 아니면 `.get("issue")`가 `AttributeError`를 냈고, 그 파싱이
    `try` 밖에 있어서 예외가 도구 밖으로 나가 SSE 스트림이 통째로 끊겼습니다. 사용자는
    자기가 승인한 수정이 됐는지 안 됐는지도 못 봅니다.
    """
    result = await _run(
        build_update_issue,
        _replies({"data": {"issueUpdate": ["upstream error"]}}, []),
        issue_id="6deed810",
        assignee_id="U1",
    )

    assert result.failed


async def test_생성_응답의_issueCreate가_깨져도_실패로_돌아온다() -> None:
    """수정과 같은 자리입니다. 한쪽만 고치면 나머지가 다음 회차에 나옵니다."""
    result = await _run(
        build_create_issue,
        _replies({"data": {"issueCreate": "upstream error"}}, []),
        team_id="T1",
        title="제목",
    )

    assert result.failed


async def test_거절_사유가_문구에_실린다() -> None:
    """**`message`만으로는 무엇을 고쳐야 할지 모릅니다.**

    Linear는 입력이 틀리면 `message`에 "Argument Validation Error"만 담고 어느 필드가
    왜 틀렸는지는 `extensions`에 둡니다. 운영에서 이슈 생성이 계속 실패하는데 로그에
    그 한 줄뿐이라 원인을 못 짚었습니다.
    """
    body = {
        "errors": [
            {
                "message": "Argument Validation Error",
                "extensions": {
                    "userPresentableMessage": "description가 너무 깁니다",
                    "meta": {"description": "too long"},
                },
            }
        ],
        "data": None,
    }

    result = await _run(build_search_issues, _replies(body, []), term="APP-249")

    assert "description가 너무 깁니다" in result.text, f"사유가 사라졌습니다: {result.text}"


async def test_extensions가_없어도_문구는_그대로다() -> None:
    """확장이 없는 오류가 더 흔합니다. 거기서 모양이 깨지면 안 됩니다."""
    body = {"errors": [{"message": "Entity not found"}], "data": None}

    result = await _run(build_search_issues, _replies(body, []), term="APP-999")

    assert result.failed
