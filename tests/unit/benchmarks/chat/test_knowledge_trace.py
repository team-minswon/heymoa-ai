"""신·구 승인 지식 사건을 기대 이름으로 옮길 때 인자와 결과의 귀속을 지키는지 확인합니다."""

import pytest

from benchmarks.chat.run import _ToolTrace
from heymoa.application.dto.turn_events import ToolFinished, ToolStarted, ToolStatus


@pytest.mark.parametrize("legacy", [False, True], ids=["v2", "legacy"])
def test_목록과_상세의_기록_이름이_바뀌어도_인자와_결과는_같은_호출에_남는다(legacy: bool) -> None:
    list_name = "project.knowledge_read" if legacy else "workspace.project_knowledge"
    detail_name = "project.knowledge_read" if legacy else "workspace.project_item"
    list_args = {
        "project": "P1",
        "limit": 12,
        "after_item_id": "0000000000001",
        "approval_version": 7,
    }
    detail_args = {
        "project": "P1",
        "item": "K1",
        "revision": 2,
        "after_relation_id": "0000000000002",
    }
    listed = ToolStarted(tool_call_id="list", tool=list_name, args=list_args)
    detail = ToolStarted(tool_call_id="detail", tool=detail_name, args=detail_args)
    trace = _ToolTrace.from_events(
        [
            listed,
            detail,
            ToolFinished(tool_call_id="detail", status=ToolStatus.ERROR, summary="판 충돌"),
            ToolFinished(tool_call_id="list", status=ToolStatus.SUCCESS, summary="목록 확인"),
        ]
    )
    assert (
        trace.names,
        trace.args,
        trace.starts,
        trace.results,
        listed.tool,
        detail.tool,
    ) == (
        ["project.knowledge_list", "project.knowledge_detail"],
        {"project.knowledge_list": [list_args], "project.knowledge_detail": [detail_args]},
        {"project.knowledge_list": 0, "project.knowledge_detail": 1},
        [
            ("project.knowledge_detail", "error", "판 충돌"),
            ("project.knowledge_list", "success", "목록 확인"),
        ],
        list_name,
        detail_name,
    )


@pytest.mark.parametrize("tool", ["workspace.knowledge_relations", "workspace.proposal_relations"])
def test_새_다중홉은_구형_단일홉_기록으로_접지_않는다(tool: str) -> None:
    args = {"hops": 2, "hop_offset": 1, "direction": "OUTGOING", "stop_on_target": False}
    trace = _ToolTrace.from_events(
        [
            ToolStarted(tool_call_id="graph", tool=tool, args=args),
            ToolFinished(tool_call_id="graph", status=ToolStatus.SUCCESS),
        ]
    )
    assert (trace.names, trace.args, trace.results) == (
        [tool],
        {tool: [args]},
        [(tool, "success", "")],
    )
