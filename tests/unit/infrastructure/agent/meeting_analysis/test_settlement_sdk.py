"""SDK의 안건 확정 출력은 새 제목을 구별하고 저장 제목과 첫 답을 보존합니다."""

from dataclasses import replace
from functools import partial
from typing import Any

import httpx
import pytest
from tests.unit.benchmarks.gateway import StructuredGateway

from heymoa.application.dto.agendas import (
    SettleAnswerDto,
    SettledAgendaDto,
    SettleProposalDto,
    SettleRequestDto,
)
from heymoa.application.identifiers.tsid import Tsid
from heymoa.domain.value_objects.language import Language
from heymoa.domain.value_objects.proposals.proposal import ProposalKind
from heymoa.infrastructure.agent.agendas.model_io import (
    SettleOutput,
    SettlePhrases,
    to_summary_answer,
)
from heymoa.infrastructure.agent.agendas.settler import LangChainAgendaSettler
from heymoa.infrastructure.llm.prompts.source import StaticPrompts
from heymoa.infrastructure.llm.registry import ModelRegistry
from heymoa.infrastructure.policies.loading import load_policies

REQUEST = SettleRequestDto(
    (
        SettleProposalDto(
            Tsid(123), ProposalKind.DECISION, "배포를 준비합니다", (1,), "가", "준비하죠"
        ),
    ),
    (),
    (),
)


@pytest.mark.parametrize("phase", ["live", "closing"])
@pytest.mark.parametrize(
    ("title", "expected"),
    [
        ("  Sprint   Planning  ", "Sprint Planning"),
        ("[긴급] D1  배포 준비", "[긴급] D1 배포 준비"),
    ],
)
async def test_실시간_기본_확정은_새_영어와_표식_제목의_공백만_정리합니다(
    phase: str, title: str, expected: str
) -> None:
    gateway = StructuredGateway(
        {
            "agendas": [{"id": 1, "title": title, "status": "OPEN"}],
            "members": [{"p": "P1", "agenda": 1}],
        }
    )
    policies = load_policies()
    async with httpx.AsyncClient(transport=gateway) as client:
        models = ModelRegistry(
            "test",
            "http://gateway.test/v1",
            timeout_seconds=5,
            providers=("openai",),
            http_client=client,
        )
        settler = LangChainAgendaSettler(
            getattr(policies.agendas, phase),
            policies.agendas,
            models,
            StaticPrompts(policies.prompt_fallbacks),
            SettlePhrases.from_phrases(policies.phrases),
            call_site=f"agenda-{phase}",
        )
        answer = await settler.settle_agendas(REQUEST, "live-test")

    assert (answer, gateway.calls) == (
        SettleAnswerDto((SettledAgendaDto(1, expected, False),), ((Tsid(123), 1),)),
        1,
    )


TWO_PROPOSALS = replace(
    REQUEST,
    proposals=(
        *REQUEST.proposals,
        SettleProposalDto(
            Tsid(124), ProposalKind.ACTION_ITEM, "인력을 충원합니다", (2,), "나", "충원하죠"
        ),
    ),
)


class RepliesGateway(StructuredGateway):
    """각 HTTP 호출에 다음 답을 내고, 마지막 답은 반복합니다."""

    def __init__(self, *replies: dict[str, Any]) -> None:
        super().__init__()
        self.replies = replies

    def _reply(self, schema: str) -> object:
        return self.replies[min(self.calls - 1, len(self.replies) - 1)]


def _two_agendas(first: str, second: str) -> dict[str, Any]:
    return {
        "agendas": [
            {"id": 1, "title": first, "status": "OPEN"},
            {"id": 2, "title": second, "status": "OPEN"},
        ],
        "members": [{"p": "P1", "agenda": 1}, {"p": "P2", "agenda": 2}],
    }


async def _sdk_settle(
    gateway: RepliesGateway, phase: str, request: SettleRequestDto = TWO_PROPOSALS
) -> SettleAnswerDto | None:
    policies = load_policies()
    async with httpx.AsyncClient(transport=gateway) as client:
        models = ModelRegistry(
            "test",
            "http://gateway.test/v1",
            timeout_seconds=5,
            providers=("openai",),
            http_client=client,
        )
        reader = (
            partial(to_summary_answer, language=Language.KO)
            if phase == "final"
            else SettleOutput.to_answer
        )
        settler = LangChainAgendaSettler(
            getattr(policies.agendas, phase),
            policies.agendas.model_copy(update={"empty_attempts": 2}),
            models,
            StaticPrompts(policies.prompt_fallbacks),
            SettlePhrases.from_phrases(policies.phrases),
            call_site=f"agenda-{phase}",
            answer_reader=reader,
        )
        return await settler.settle_agendas(request, "duplicate-title-test")


@pytest.mark.parametrize(
    ("phase", "titles"),
    [
        ("live", ("예산 편성", " 예산   편성 ")),
        ("closing", ("예산 편성", "예산 편성")),
        ("final", ("예산 편성", "예산 편성")),
        ("final", ("[긴급] 예산 편성", "D1 예산 편성")),
    ],
)
async def test_다른_새_안건의_중복_제목을_거절하고_다음_정상_답으로_복구합니다(
    phase: str, titles: tuple[str, str]
) -> None:
    gateway = RepliesGateway(_two_agendas(*titles), _two_agendas("예산 편성", "인력 충원"))
    answer = await _sdk_settle(gateway, phase)
    assert (answer, gateway.calls) == (
        SettleAnswerDto(
            (SettledAgendaDto(1, "예산 편성", False), SettledAgendaDto(2, "인력 충원", False)),
            ((Tsid(123), 1), (Tsid(124), 2)),
        ),
        2,
    )


@pytest.mark.parametrize("phase", ["live", "closing", "final"])
async def test_중복_제목이_반복되면_재시도_예산_뒤_빈_실패를_돌려줍니다(phase: str) -> None:
    gateway = RepliesGateway(_two_agendas("예산 편성", "예산 편성"))
    answer = await _sdk_settle(gateway, phase)
    assert (answer, gateway.calls) == (None, 2)


async def test_저장된_같은_제목의_두_안건은_요약_필터와_중복_거절에서_보존합니다() -> None:
    saved = "[긴급] 배포 준비"
    gateway = RepliesGateway(_two_agendas(saved, saved))
    request = replace(TWO_PROPOSALS, prior_titles=((saved, False), (saved, False)))
    answer = await _sdk_settle(gateway, "final", request)
    assert (answer, gateway.calls) == (
        SettleAnswerDto(
            (SettledAgendaDto(1, saved, False), SettledAgendaDto(2, saved, False)),
            ((Tsid(123), 1), (Tsid(124), 2)),
        ),
        1,
    )


async def test_같은_번호의_뒤쪽_중복_제목은_새_안건_중복으로_세지_않습니다() -> None:
    output = _two_agendas("예산 편성", "인력 충원")
    output["agendas"].insert(1, {"id": 1, "title": "인력 충원", "status": "DONE"})
    gateway = RepliesGateway(output)
    answer = await _sdk_settle(gateway, "final")
    assert (answer, gateway.calls) == (
        SettleAnswerDto(
            (SettledAgendaDto(1, "예산 편성", False), SettledAgendaDto(2, "인력 충원", False)),
            ((Tsid(123), 1), (Tsid(124), 2)),
        ),
        1,
    )


async def test_하나였던_저장_제목을_두_안건으로_늘린_답은_거절하고_복구합니다() -> None:
    gateway = RepliesGateway(
        _two_agendas("예산 편성", "예산 편성"), _two_agendas("예산 편성", "인력 충원")
    )
    request = replace(TWO_PROPOSALS, prior_titles=(("예산 편성", False),))
    answer = await _sdk_settle(gateway, "final", request)
    assert (answer, gateway.calls) == (
        SettleAnswerDto(
            (SettledAgendaDto(1, "예산 편성", False), SettledAgendaDto(2, "인력 충원", False)),
            ((Tsid(123), 1), (Tsid(124), 2)),
        ),
        2,
    )
