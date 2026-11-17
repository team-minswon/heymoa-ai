"""checkpoint 저장기의 직렬화 허용 목록 — 승인 결정은 되살리고, 목록에 없는 타입은 막습니다."""

from enum import StrEnum
from typing import Any

from langgraph.checkpoint.serde.event_hooks import register_serde_event_listener

from heymoa.domain.value_objects.chat.approval import ApprovalDecision
from heymoa.infrastructure.persistence.checkpoints.checkpoint_saver import PgCheckpointSaver
from heymoa.infrastructure.persistence.database.engine import create_engine
from heymoa.infrastructure.persistence.database.transaction_runner import TransactionRunner

URL = "postgresql+psycopg://u:p@localhost/db"


class _Reports:
    def report_wait(self, *_: Any) -> None: ...

    def report_hold(self, *_: Any) -> None: ...

    def report_error(self, *_: Any) -> None: ...


def _saver() -> PgCheckpointSaver:
    return PgCheckpointSaver(TransactionRunner(create_engine(URL), _Reports()))


def _round_trip(value: object) -> tuple[object, list[str]]:
    """저장기의 직렬화기로 한 번 쓰고 읽어, 되읽은 값과 그동안 난 허용 목록 사건을 줍니다."""
    kinds: list[str] = []
    unregister = register_serde_event_listener(lambda event: kinds.append(event["kind"]))
    try:
        serde = _saver().serde
        return serde.loads_typed(serde.dumps_typed(value)), kinds
    finally:
        unregister()


def test_승인_결정을_허용_목록_경고_없이_되읽는다() -> None:
    """허용 목록에 없으면 되읽을 때마다 운영 로그에 경고가 한 줄씩 납니다."""
    _, kinds = _round_trip({"call-1": ApprovalDecision.APPROVED})

    assert kinds == []


class _Unlisted(StrEnum):
    VALUE = "VALUE"


def test_승인_결정을_enum_으로_되읽는다() -> None:
    restored, _ = _round_trip({"call-1": ApprovalDecision.REJECTED})

    assert type(restored["call-1"]) is ApprovalDecision  # type: ignore[index]


def test_허용_목록에_없는_타입은_엄격_모드처럼_막는다() -> None:
    """환경 변수 `LANGGRAPH_STRICT_MSGPACK` 와 LangGraph 기본값이 바뀌어도 같은 동작이 되게 합니다."""
    restored, _ = _round_trip({"x": _Unlisted.VALUE})

    assert type(restored["x"]) is str  # type: ignore[index]
