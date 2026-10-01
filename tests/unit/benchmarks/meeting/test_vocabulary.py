"""APP-601 이전의 회의 관계 기록을 지금 어휘로 바꿔 읽는지 봅니다. 방향이 뒤집힌 둘은 끝점도 뒤집힙니다."""

import pytest

from benchmarks.meeting.outputs import RegionOutputs
from benchmarks.meeting.vocabulary import read_kind
from heymoa.domain.value_objects.meeting_relation import MeetingRelationKind
from tests.unit.benchmarks.meeting.checks.rows import ACTION, DECISION, relation, row


def produced(kind: str) -> tuple[str, str, MeetingRelationKind]:
    """결정 → 할 일 방향으로 기록된 옛 관계 하나를 읽은 (출발, 도착, 종류)입니다."""
    (read,) = RegionOutputs.from_row(row([relation(DECISION, ACTION, kind=kind)])).relations
    return str(read.source.id), str(read.target.id), read.kind


def test_결정이_할_일을_실행하던_기록은_할_일이_결정을_구현하는_관계로_읽습니다() -> None:
    assert produced("EXECUTES") == (ACTION, DECISION, MeetingRelationKind.IMPLEMENTS)


def test_대응하던_기록은_대응_관계로_끝점을_뒤집어_읽습니다() -> None:
    assert produced("RESPONDS_TO") == (ACTION, DECISION, MeetingRelationKind.ADDRESSES)


def test_방향이_같은_옛_이름은_끝점을_그대로_둡니다() -> None:
    assert produced("RESOLVES") == (DECISION, ACTION, MeetingRelationKind.ADDRESSES)


def test_옛_이름도_지금_이름도_아니면_읽지_않습니다() -> None:
    with pytest.raises(ValueError):
        read_kind("CAUSES")
