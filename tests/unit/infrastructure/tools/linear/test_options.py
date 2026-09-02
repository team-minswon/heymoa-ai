"""팀·팀 옵션 도구. 만들기 사슬의 앞 두 단계입니다.

각 단계가 다음 단계의 인자를 줍니다. 이게 없으면 모델이 id를 지어냅니다.
반환 문자열이 아니라 **네트워크로 나가는 payload**를 봅니다.
"""

from typing import Any

from heymoa.infrastructure.tools import default_catalog
from heymoa.infrastructure.tools.linear.options import build_list_team_options
from tests.factories.chat import token_for
from tests.factories.policies import RENDERING
from tests.unit.infrastructure.tools.harness import replies as _replies
from tests.unit.infrastructure.tools.harness import run as _run
from tests.unit.infrastructure.tools.linear.bodies import TEAM_OPTIONS_BODY

TOKEN = token_for("linear")

# ── 팀 옵션: 네 묶음을 한 번에 ────────────────────────────────────────


async def test_팀_옵션이_네_묶음을_한_번에_돌려준다() -> None:
    """**호출은 한 번입니다.** 사람·라벨·상태를 도구 셋으로 쪼개면 모델 왕복이 세 번이 됩니다."""
    sent: list[dict[str, Any]] = []

    result = await _run(build_list_team_options, _replies(TEAM_OPTIONS_BODY, sent), team_id="T1")

    assert len(sent) == 1
    assert sent[0]["variables"] == {"teamId": "T1"}
    for expected in ("Sprint 2", "한지원", "Todo", "heymoa-ai"):
        assert expected in result.text


async def test_긴_앞_섹션이_상태와_라벨을_밀어내지_않는다() -> None:
    """**`clamp`는 끝에서부터 자릅니다.** 섹션마다 예산을 나눠 갖지 않으면 프로젝트·담당자가
    4000자를 다 먹고 `[상태]`·`[라벨]`이 통째로 사라져서, 모델이 상태 id도 라벨 id도
    못 고르고 빠졌다는 것조차 모릅니다."""
    long = "긴프로젝트이름" * 8
    body: dict[str, Any] = {
        "data": {
            "team": {
                "projects": {
                    "nodes": [{"id": f"P{i}", "name": long, "state": "planned"} for i in range(50)]
                },
                "members": {"nodes": [{"id": f"U{i}", "name": long} for i in range(50)]},
                "states": {"nodes": [{"id": "S1", "name": "Todo"}]},
            },
            "issueLabels": {"nodes": [{"id": "L1", "name": "heymoa-ai"}]},
        }
    }

    result = await _run(build_list_team_options, _replies(body, []), team_id="T1")
    delivered = default_catalog(RENDERING).clamp_result("linear_list_team_options", result.text)

    for section in ("[프로젝트]", "[담당자]", "[상태]", "[라벨]"):
        assert section in delivered, f"{section}이 예산에 밀려 사라졌습니다: {delivered[-200:]}"


async def test_잘린_섹션이_잘렸다고_말한다() -> None:
    """목록이 잘렸는데 조용하면 모델이 "없는 것"으로 읽고 사용자에게 안 물어봅니다."""
    long = "긴프로젝트이름" * 8
    body: dict[str, Any] = {
        "data": {
            "team": {
                "projects": {
                    "nodes": [{"id": f"P{i}", "name": long, "state": "planned"} for i in range(50)]
                }
            },
            "issueLabels": {"nodes": [{"id": "L1", "name": "heymoa-ai"}]},
        }
    }

    result = await _run(build_list_team_options, _replies(body, []), team_id="T1")

    assert "생략했습니다" in result.text


async def test_프로젝트_nodes가_깨져도_실패로_돌아온다() -> None:
    """`_nodes`가 항목 모양을 안 보던 예전 코드는 `projects.nodes`에 딕셔너리가 아닌
    값이 섞여도 그대로 통과시켜 `n['name']`에서 `TypeError`를 냈습니다. `sections`
    구성이 `_query`의 `try` 밖에 있어서 그 예외가 도구 밖으로 새 나갔습니다."""
    body: dict[str, Any] = {
        "data": {
            "team": {"projects": {"nodes": ["upstream error"]}},
            "issueLabels": {"nodes": []},
        }
    }

    result = await _run(build_list_team_options, _replies(body, []), team_id="T1")

    assert result.failed


async def test_전역_라벨이_팀_라벨과_함께_나온다() -> None:
    """`Bug`·`Improvement`·`Feature`는 팀에 안 걸린 전역 라벨입니다. `team { labels }`로 짜면
    이 셋을 못 봅니다. 그래서 라벨만 루트 `issueLabels`에서 가져옵니다."""
    sent: list[dict[str, Any]] = []

    result = await _run(build_list_team_options, _replies(TEAM_OPTIONS_BODY, sent), team_id="T1")

    assert "issueLabels" in sent[0]["query"]
    assert "Bug" in result.text
