"""안건 후보 답 누락과 명시적 무관 판정의 관측을 구별합니다."""

from dataclasses import replace

import pytest
from tests.unit.infrastructure.agent.meeting_analysis.test_link_graph import (
    POLICY,
    Embedder,
    _agendas,
)
from tests.unit.infrastructure.agent.meeting_analysis.test_meeting_model import Model, _retry, build
from tests.unit.infrastructure.agent.meeting_analysis.test_within_relation_graph import _meeting

from heymoa.application.dto.meeting_analysis.input import MeetingInputDto
from heymoa.application.identifiers.tsid import Tsid
from heymoa.infrastructure.agent.analysis.link_graph import LangGraphMeetingLinker


def _unrelated(here: str, candidate: str) -> dict[str, str]:
    return {"b": here, "a": candidate, "grade": "무관", "reason": "다른 논의입니다.", "against": ""}


@pytest.mark.parametrize(
    ("pairs", "expected"),
    [
        ([], ["agenda_link"]),
        ([_unrelated("B1", "A1")], ["agenda_link"]),
        ([_unrelated("B1", "A1")] * 3, ["agenda_link"]),
        (
            [_unrelated("B1", "A1"), _unrelated("B2", "A1"), _unrelated("B2", "A2")],
            [],
        ),
    ],
    ids=["empty", "missing-B2", "duplicate-B1-A1", "explicit-unrelated"],
)
async def test_안건_쌍의_답_누락을_정상_무관_판정과_구별합니다(
    meeting: MeetingInputDto, pairs: list[dict[str, str]], expected: list[str]
) -> None:
    inputs = _meeting(meeting)
    agendas = _agendas(inputs)
    segment = agendas.segments[0]
    agendas = replace(
        agendas,
        segments=tuple(
            replace(segment, ref=f"a-{n}", proposals=(proposal,))
            for n, proposal in enumerate(segment.proposals)
        ),
    )
    stages: list[str] = []
    generator = build(Model({"pairs": pairs}), retry=_retry())
    linker = LangGraphMeetingLinker(generator.links, Embedder(), POLICY, 4, stages.append)
    await linker.link_agendas(inputs, agendas, Tsid(92))

    assert stages == expected
