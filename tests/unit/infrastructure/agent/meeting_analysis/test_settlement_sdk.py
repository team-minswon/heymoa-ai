"""실시간 확정은 요약용 출력 필터와 분리된 기본 변환을 사용합니다."""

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
from heymoa.domain.value_objects.proposal import ProposalKind
from heymoa.infrastructure.agent.agendas.settler import LangChainAgendaSettler
from heymoa.infrastructure.llm.prompts import StaticPrompts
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
        )
        answer = await settler.settle_agendas(REQUEST, "live-test")

    assert (answer, gateway.calls) == (
        SettleAnswerDto((SettledAgendaDto(1, expected, False),), ((Tsid(123), 1),)),
        1,
    )
