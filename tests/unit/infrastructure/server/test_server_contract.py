"""우리가 부르는 heymoa-server 경로가 계약에 실제로 있는가.

**픽스처로는 못 잡는 자리입니다.** 우리 단위 테스트는 우리가 만든 응답으로 돌아서, 경로가
바뀌어도 전부 초록입니다. 실제로 두 경로가 바뀐 것을 모르고 있다가 서버를 띄워서야
찾았습니다 — 그동안 worker 는 매 폴링 404 를 받고 lane 은 아무것도 안 했을 것입니다.

`openapi3-server.yml` 은 heymoa-server 의 빌드 생성물이라 그쪽 코드가 곧 정본입니다.
그것과 우리 클라이언트를 여기서 맞춥니다.
"""

from typing import Any

from tests.contracts import read_contract

CONTRACT = "contracts/specs/openapi3-server.yml"

CALLED_PATHS = (
    "/internal/v1/notes/transcript-cursors",
    "/internal/v1/notes/{noteId}/transcript",
    "/internal/v1/notes/{noteId}/transcript-analysis-snapshot",
    "/internal/v1/notes/{noteId}/transcript-analysis-runs/{runId}",
    "/internal/v1/notes/{noteId}/proposal-changes",
    "/internal/v1/notes/{noteId}/context",
    "/internal/v1/workspaces/{workspaceId}/notes",
    "/internal/v1/meeting-analyses/{requestId}",
)
"""heymoa-ai 가 실제로 부르는 경로 전부.

여기 없는 것을 부르기 시작하면 이 목록도 같이 늘려야 합니다 — 안 늘리면 다음에 그 경로가
바뀌어도 안 걸립니다.
"""


def _paths() -> dict[str, Any]:
    paths: dict[str, Any] = read_contract(CONTRACT)["paths"]
    return paths


def test_우리가_부르는_경로가_전부_계약에_있다() -> None:
    """**있는 경로를 부르는지가 전부입니다.** 없으면 매 호출이 404 입니다."""
    missing = [path for path in CALLED_PATHS if path not in _paths()]

    assert missing == []


def test_회의_분석_본문_조회는_GET이다() -> None:
    """큐 메시지에는 요청 ID 만 있습니다. 본문을 못 받으면 메시지가 DLQ 로 갑니다."""
    assert "get" in _paths()["/internal/v1/meeting-analyses/{requestId}"]


def test_전사_커서_조회는_GET이다() -> None:
    assert "get" in _paths()["/internal/v1/notes/transcript-cursors"]


def test_전사_조회는_after와_limit을_받는다() -> None:
    """이름이 바뀌면 우리가 보낸 값이 조용히 무시되고 매번 처음부터 읽습니다."""
    operation = _paths()["/internal/v1/notes/{noteId}/transcript"]["get"]
    names = {parameter["name"] for parameter in operation.get("parameters", ())}

    assert {"after", "limit"} <= names


def test_snapshot은_afterSequence와_toSequence를_받는다() -> None:
    operation = _paths()["/internal/v1/notes/{noteId}/transcript-analysis-snapshot"]["get"]
    names = {parameter["name"] for parameter in operation.get("parameters", ())}

    assert {"afterSequence", "toSequence"} <= names


def test_분류_결과_적용은_PUT이고_회수는_GET이다() -> None:
    """적용과 회수가 같은 경로를 메서드로 가릅니다. 하나가 바뀌면 재시도가 통째로 막힙니다."""
    operation = _paths()["/internal/v1/notes/{noteId}/transcript-analysis-runs/{runId}"]

    assert {"put", "get"} <= set(operation)


def test_명제_변경_피드는_since와_limit을_받는다() -> None:
    operation = _paths()["/internal/v1/notes/{noteId}/proposal-changes"]["get"]
    names = {parameter["name"] for parameter in operation.get("parameters", ())}

    assert {"since", "limit"} <= names
