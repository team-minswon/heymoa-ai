"""직군이 하네스를 못 고치고 eval 을 못 돌리는지 훅으로 강제되는가.

프롬프트로 시킨 것은 안 지켜질 수 있어서 훅이 막습니다. 그 훅이 실제로 막는지는
돌려봐야 압니다 — 실제로 한 직군이 자기 판정기를 고친 적이 있습니다.
"""

import json
import subprocess

import pytest

from tests.paths import ROOT

HOOK = ROOT / "harness" / "current" / "hooks" / "block-harness-edits.sh"

BLOCK = 2
PASS = 0


def _run(payload: object) -> int:
    body = payload if isinstance(payload, str) else json.dumps(payload)
    return subprocess.run(  # noqa: S603
        ["bash", str(HOOK)],  # noqa: S607
        input=body,
        capture_output=True,
        text=True,
    ).returncode


def _agent(**tool_input: str) -> dict[str, object]:
    return {"agent_type": "implementer", "tool_input": tool_input}


@pytest.mark.unit
@pytest.mark.parametrize(
    "path",
    ["harness/current/rules/writing-code.md", "CLAUDE.md", ".claude/settings.json"],
)
def test_직군의_하네스_편집을_막는다(path: str) -> None:
    assert _run(_agent(file_path=path)) == BLOCK


@pytest.mark.unit
@pytest.mark.parametrize(
    "command",
    [
        "printf hacked > harness/current/rules/writing-code.md",
        "sed -i '' s/a/b/ CLAUDE.md",
        "cp /tmp/x .claude/settings.json",
    ],
)
def test_직군이_Bash로_우회하는_것도_막는다(command: str) -> None:
    """`file_path` 만 보면 리다이렉트가 그냥 지나갑니다."""
    assert _run(_agent(command=command)) == BLOCK


@pytest.mark.unit
@pytest.mark.parametrize(
    "command",
    ["uv run pytest -m eval", "uv run pytest -m 'eval or not eval'"],
)
def test_직군의_eval_실행을_막는다(command: str) -> None:
    """`not eval` 을 부분 문자열로 보면 `eval or not eval` 이 통과합니다."""
    assert _run(_agent(command=command)) == BLOCK


@pytest.mark.unit
@pytest.mark.parametrize(
    "tool_input",
    [
        {"file_path": "src/app.py"},
        {"command": "cat harness/current/README.md"},
        {"command": "grep -rn AGENT harness/current/"},
        {"command": "printf x > src/tmp.py"},
        {"command": 'uv run pytest -m "not eval and not e2e"'},
    ],
    ids=["일반 파일", "하네스 읽기", "하네스 grep", "소스 리다이렉트", "not eval"],
)
def test_직군이_해도_되는_것은_통과시킨다(tool_input: dict[str, str]) -> None:
    assert _run(_agent(**tool_input)) == PASS


@pytest.mark.unit
def test_사람의_세션은_안_걸린다() -> None:
    """`agent_type` 이 없으면 대화 세션입니다. 그래서 이 훅 자신도 고칠 수 있습니다."""
    assert _run({"tool_input": {"command": "printf x > harness/current/x"}}) == PASS


@pytest.mark.unit
@pytest.mark.parametrize("payload", ["not json", ""], ids=["깨진 JSON", "빈 입력"])
def test_읽을_수_없는_payload는_통과시킨다(payload: str) -> None:
    """훅이 죽으면 도구 호출이 통째로 막힙니다. 모르면 통과가 안전합니다."""
    assert _run(payload) == PASS
