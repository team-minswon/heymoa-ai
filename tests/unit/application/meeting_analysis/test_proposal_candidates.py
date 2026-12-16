from dataclasses import replace
from datetime import UTC, datetime

import pytest

from heymoa.application.dto.meeting_analysis.input import (
    MeetingInputDto,
    MeetingProposalDto,
    ProposalReferenceDto,
)
from heymoa.application.dto.meeting_analysis.relation_pairs import RelationTargetDto
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.services.meeting_analysis.relations.proposal_candidates import (
    rank_prior_candidates,
)
from heymoa.domain.value_objects.proposals.proposal import ProposalKind
from heymoa.infrastructure.policies.loading import load_policies

POLICY = load_policies().meeting_analysis.meeting_links


def _source(meeting: MeetingInputDto) -> MeetingProposalDto:
    return replace(
        next(p for p in meeting.current_items if p.kind is ProposalKind.DECISION),
        content="캐시 도입",
    )


def _target(n: int, content: str, kind: ProposalKind = ProposalKind.DECISION) -> RelationTargetDto:
    return RelationTargetDto(
        Tsid(90),
        ProposalReferenceDto(Tsid(900 + n), 1),
        kind,
        content,
        (),
        datetime(2026, 10, n, tzinfo=UTC),
    )


def test_글자가_겹치지_않아도_의미_문턱을_넘으면_후보에_담습니다(meeting: MeetingInputDto) -> None:
    source = _source(meeting)
    target = _target(1, "응답 속도 향상")
    vectors = {source.content: (1.0, 0.0), target.content: (1.0, 0.0)}

    assert rank_prior_candidates(source, (target,), vectors, POLICY) == (target,)


def test_표면_일치만_큰_항목보다_의미와_최근성도_높은_항목을_먼저_놓습니다(
    meeting: MeetingInputDto,
) -> None:
    source = _source(meeting)
    literal, related = _target(1, "캐시 도입안"), _target(2, "캐시 적용")
    vectors = {
        source.content: (1.0, 0.0),
        literal.content: (0.0, 1.0),
        related.content: (1.0, 0.0),
    }

    assert rank_prior_candidates(source, (literal, related), vectors, POLICY)[0] == related


@pytest.mark.parametrize("bad", [(), (0.0, 0.0), (float("nan"), 1.0), (float("inf"), 1.0), (1.0,)])
def test_깨진_벡터는_그_항목의_의미_축만_빼고_글자_후보를_남깁니다(
    meeting: MeetingInputDto, bad: tuple[float, ...]
) -> None:
    source = _source(meeting)
    target = _target(1, "캐시 적용")
    vectors = {source.content: (1.0, 0.0), target.content: bad}

    assert rank_prior_candidates(source, (target,), vectors, POLICY) == (target,)


def test_벡터가_없고_글자_문턱도_못_넘으면_최근성만으로_후보가_되지_않습니다(
    meeting: MeetingInputDto,
) -> None:
    assert rank_prior_candidates(_source(meeting), (_target(1, "분기 예산"),), {}, POLICY) == ()


def test_새_후보는_상위_열둘까지_최근_순으로_고릅니다(meeting: MeetingInputDto) -> None:
    targets = tuple(_target(n, "캐시 도입") for n in range(1, 16))

    assert rank_prior_candidates(_source(meeting), targets, {}, POLICY) == tuple(
        reversed(targets[3:])
    )


def test_할_일은_실행_대상이던_결정을_후보로_삼지_않습니다(meeting: MeetingInputDto) -> None:
    source = replace(_source(meeting), kind=ProposalKind.ACTION_ITEM)

    assert rank_prior_candidates(source, (_target(1, "캐시 도입"),), {}, POLICY) == ()
