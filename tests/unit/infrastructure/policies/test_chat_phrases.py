"""채팅 코드가 읽는 문구 이름이 한국어 문구 파일에 모두 있는지입니다. 빠지면 그 렌더가 턴 중에 멈춥니다."""

import re
from pathlib import Path

from heymoa.application.dto.project_knowledge import KnowledgeReadFailure
from heymoa.domain.value_objects.proposals.proposal import CloseReason, ProposalKind
from heymoa.domain.value_objects.task import TaskStatus
from tests.factories.policies import PHRASES

_SOURCE = Path(__file__).parents[4] / "src" / "heymoa"
_KEY = re.compile(r"""["'](chat/[a-z_]+/[A-Za-z_/]+)["']""")


def _written_keys() -> set[str]:
    return {
        key
        for path in _SOURCE.rglob("*.py")
        for key in _KEY.findall(path.read_text(encoding="utf-8"))
        if not key.endswith("/")
    }


def _enum_keys() -> set[str]:
    return {
        *(f"chat/proposals/kind/{kind.value}" for kind in ProposalKind),
        *(f"chat/proposals/closed/{reason.value}" for reason in CloseReason),
        *(f"chat/knowledge/task_status/{status.name}" for status in TaskStatus),
        *(f"chat/knowledge/failure/{code.name}" for code in KnowledgeReadFailure),
        *(f"chat/plan/status/{status}" for status in ("pending", "done", "failed", "blocked")),
    }


def test_코드에_적은_채팅_문구_이름은_한국어_문구_파일에_있다() -> None:
    assert _written_keys() - PHRASES.keys() == set()


def test_값으로_고르는_채팅_문구_이름도_한국어_문구_파일에_있다() -> None:
    assert _enum_keys() - PHRASES.keys() == set()
