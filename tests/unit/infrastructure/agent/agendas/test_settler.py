import logging
from collections.abc import Callable
from dataclasses import replace
from functools import partial
from typing import Any
from unittest.mock import Mock

import pytest
from langchain_core.messages import AIMessage
from langchain_core.runnables import RunnableLambda
from tests.unit.infrastructure.observability.test_model_references import _observer, _points

from heymoa.application.dto.agendas import SettleAnswerDto, SettleProposalDto, SettleRequestDto
from heymoa.application.identifiers.tsid import new_tsid
from heymoa.application.interfaces.live.errors import LiveModelRetryableError
from heymoa.application.interfaces.meeting_analysis import MeetingModelBlockedError
from heymoa.domain.value_objects.language import Language
from heymoa.domain.value_objects.proposals.proposal import ProposalKind
from heymoa.infrastructure.agent.agendas.model_io import (
    SettleOutput,
    SettlePhrases,
    render_settle_request,
    to_summary_answer,
)
from heymoa.infrastructure.agent.agendas.settler import LangChainAgendaSettler
from heymoa.infrastructure.llm.prompts.source import StaticPrompts
from heymoa.infrastructure.llm.registry import ModelRegistry
from heymoa.infrastructure.observability.model.references import UnknownReferenceObserver
from heymoa.infrastructure.policies.loading import load_policies

P1, P2 = new_tsid(), new_tsid()
_SUMMARY_ANSWER = partial(to_summary_answer, language=Language.KO)

REQUEST = SettleRequestDto(
    proposals=(
        SettleProposalDto(P1, ProposalKind.DECISION, "예산을 줄인다", (3,), "가", "예산 줄이죠"),
        SettleProposalDto(
            P2, ProposalKind.ACTION_ITEM, "견적을 받는다", (7,), "나", "견적 받을게요"
        ),
    ),
    prior_titles=(("예산", False),),
    prior_members=((P1, 1),),
)
EMPTY: dict[str, Any] = {"agendas": [], "members": []}
SETTLED: dict[str, Any] = {
    "agendas": [{"id": 1, "title": "예산  조정", "status": "OPEN"}],
    "members": [{"p": "P1", "agenda": 1}, {"p": "P2", "agenda": 9}],
}


class Model:
    def __init__(self, *outputs: dict[str, Any]) -> None:
        self.outputs = list(outputs)
        self.calls = 0
        self.requests: list[tuple[Any, dict[str, Any]]] = []

    def with_structured_output(self, schema: Any, **kwargs: Any) -> RunnableLambda[Any, Any]:
        self.requests.append((schema, kwargs))

        async def invoke(_: Any) -> dict[str, Any]:
            self.calls += 1
            return {"raw": AIMessage(content=""), "parsed": self.outputs.pop(0)}

        return RunnableLambda(invoke)


PHRASES = SettlePhrases.from_phrases(load_policies().phrases)


def _settler(
    model: Model,
    answer_reader: Callable[
        [SettleOutput, SettleRequestDto], SettleAnswerDto
    ] = SettleOutput.to_answer,
    call_site: str = "live-agenda",
    references: UnknownReferenceObserver | None = None,
) -> LangChainAgendaSettler:
    policies = load_policies()
    registry = Mock(spec=ModelRegistry)
    registry.chat_model.return_value = model
    return LangChainAgendaSettler(
        policies.agendas.live,
        policies.agendas,
        registry,
        StaticPrompts(policies.prompt_fallbacks),
        PHRASES,
        call_site=call_site,
        references=references,
        answer_reader=answer_reader,
    )


async def test_empty_answer_is_retried() -> None:
    model = Model(EMPTY, SETTLED)
    await _settler(model).settle_agendas(REQUEST, "run")
    assert model.calls == 2


async def test_repeated_empty_answers_give_none() -> None:
    model = Model(EMPTY, EMPTY, EMPTY)
    assert await _settler(model).settle_agendas(REQUEST, "run") is None


async def test_answer_maps_labels_and_drops_unknown_agenda() -> None:
    answer = await _settler(Model(SETTLED)).settle_agendas(REQUEST, "run")
    assert answer is not None and answer.members == ((P1, 1), (P2, None))


async def test_title_whitespace_is_collapsed() -> None:
    answer = await _settler(Model(SETTLED)).settle_agendas(REQUEST, "run")
    assert answer is not None and answer.agendas[0].title == "예산 조정"


@pytest.mark.parametrize("title", ["[긴급] 배포 준비", "Release preparation", "D1 배포"])
async def test_모델이_되풀이한_저장_제목은_번호가_바뀌어도_보존한다(title: str) -> None:
    request = replace(REQUEST, prior_titles=((title, False),))
    output = {
        "agendas": [{"id": 2, "title": title, "status": "OPEN"}],
        "members": [{"p": "P1", "agenda": 2}],
    }
    answer = await _settler(Model(output), _SUMMARY_ANSWER).settle_agendas(request, "run")
    assert answer is not None and answer.agendas[0].title == title


async def test_거른_뒤_빈_모델_제목은_안건_없음으로_세지_않는다() -> None:
    output = {
        "agendas": [{"id": 1, "title": "[MODEL] D1 Release preparation", "status": "OPEN"}],
        "members": [{"p": "P1", "agenda": 1}],
    }
    model = Model(output, output, output)
    answer = await _settler(model, _SUMMARY_ANSWER).settle_agendas(REQUEST, "run")
    assert (answer, model.calls) == (None, 3)


async def test_repeated_agenda_number_keeps_first_title() -> None:
    """같은 번호를 두 번 내면 마지막 제목이 조용히 덮지 않습니다."""
    twice = {
        "agendas": [
            {"id": 1, "title": "예산", "status": "OPEN"},
            {"id": 1, "title": "[MODEL] D1 Release preparation", "status": "OPEN"},
        ],
        "members": [{"p": "P1", "agenda": 1}],
    }
    answer = await _settler(Model(twice), _SUMMARY_ANSWER).settle_agendas(REQUEST, "run")
    assert answer is not None and [a.title for a in answer.agendas] == ["예산"]


def test_render_has_no_count_header() -> None:
    assert render_settle_request(REQUEST, PHRASES).startswith("요약:\nP1 (DECISION) 예산을 줄인다")


def test_render_lists_prior_agendas_and_members() -> None:
    assert render_settle_request(REQUEST, PHRASES).endswith(
        "앞서 정한 안건:\n1. 예산\n앞서 정한 소속:\nP1 → 1"
    )


def test_전사를_실으면_전사가_먼저이고_요약에는_근거_줄_번호만_붙는다() -> None:
    """끝 마무리는 전사 전체를 읽으므로 근거 발화를 줄 옆에 겹쳐 싣지 않습니다."""
    request = replace(REQUEST, transcript=((3, "가 발화"), (7, "나 발화")))
    assert render_settle_request(request, PHRASES).startswith(
        "전사:\n3 가 발화\n7 나 발화\n\n요약:\nP1 (DECISION) 예산을 줄인다 — 근거 줄 3\n"
    )


async def test_outage_on_every_attempt_is_raised_not_empty() -> None:
    """빈 답으로 돌려주면 부르는 쪽이 묶음 수를 남기고 성공으로 셉니다."""

    class Down(Model):
        def with_structured_output(self, schema: Any, **_: Any) -> RunnableLambda[Any, Any]:
            async def invoke(_: Any) -> dict[str, Any]:
                raise TimeoutError("gateway")

            return RunnableLambda(invoke)

    with pytest.raises(LiveModelRetryableError):
        await _settler(Down()).settle_agendas(REQUEST, "run")


async def test_스키마는_명제_수와_무관하게_같다() -> None:
    """스키마가 요청 맨 앞에 실려, 명제 수로 바뀌면 그 뒤 지시까지 캐시를 놓칩니다."""
    one = replace(REQUEST, proposals=REQUEST.proposals[:1], prior_members=())
    model = Model(SETTLED, {**SETTLED, "members": [{"p": "P1", "agenda": 1}]})
    settler = _settler(model)
    await settler.settle_agendas(REQUEST, "run")
    await settler.settle_agendas(one, "run")
    assert model.requests[0][0] == model.requests[1][0]


async def test_캐시_키는_호출_지점마다_갈린다() -> None:
    live, close = Model(SETTLED), Model(SETTLED)
    await _settler(live).settle_agendas(REQUEST, "note")
    await _settler(close, call_site="live-agenda-close").settle_agendas(REQUEST, "note")
    keys = [m.requests[0][1]["prompt_cache_key"] for m in (live, close)]
    assert keys[0].startswith("live-agenda:") and keys[1].startswith("live-agenda-close:")


async def test_입력에_없는_명제_번호는_그_소속만_깎고_다시_부르지_않는다() -> None:
    """답을 통째로 버리면 긴 회의에서 한 주기에 세 번 부르고도 안건이 안 바뀝니다."""
    unknown = {**SETTLED, "members": [*SETTLED["members"], {"p": "P9", "agenda": 1}]}
    model = Model(unknown)
    expected = await _settler(Model(SETTLED)).settle_agendas(REQUEST, "run")
    answer = await _settler(model).settle_agendas(REQUEST, "run")
    assert (model.calls, answer) == (1, expected)


async def test_입력에_없는_명제_번호가_섞인_답을_센다() -> None:
    unknown = {**SETTLED, "members": [*SETTLED["members"], {"p": "P9", "agenda": 1}]}
    references = Mock(spec=UnknownReferenceObserver)
    await _settler(Model(unknown), references=references).settle_agendas(REQUEST, "run")
    references.report_unknown.assert_called_once_with("live-agenda")


async def test_회의_뒤_최종의_캐시_키는_실행마다_갈린다() -> None:
    """회의 뒤 최종은 실행 id 로 적중을 묶습니다. 범위가 빠지면 모든 회의가 한 키로 섞입니다."""
    model = Model(SETTLED, SETTLED)
    settler = _settler(model, call_site="agenda-final")
    await settler.settle_agendas(REQUEST, "0HZX2K7M9Q4AF")
    await settler.settle_agendas(REQUEST, "0HZX2K7M9Q4AH")
    keys = [kwargs["prompt_cache_key"] for _, kwargs in model.requests]
    assert keys[0] != keys[1]


async def test_없는_명제_번호가_시도를_다_쓰면_빈_답이고_버린_답마다_센다() -> None:
    unknown = {**SETTLED, "members": [{"p": "P9", "agenda": 1}]}
    observer, reader = _observer()
    model = Model(unknown, unknown, unknown)
    answer = await _settler(model, references=observer).settle_agendas(REQUEST, "run")
    assert (answer, _points(reader)) == (None, {"live-agenda": 3})


async def test_없는_명제_번호_로그에는_번호_자리의_본문이_남지_않는다(
    caplog: pytest.LogCaptureFixture,
) -> None:
    leaked = {**SETTLED, "members": [*SETTLED["members"], {"p": "예산은 삼월까지", "agenda": 1}]}
    await _settler(Model(leaked)).settle_agendas(REQUEST, "run")
    assert "예산" not in caplog.text


def test_확정_문구가_빠진_언어는_조립할_때_멈춘다() -> None:
    with pytest.raises(KeyError):
        SettlePhrases.from_phrases({})


@pytest.mark.parametrize("kind", ["content_filter", "refusal"])
async def test_회의_뒤_안건_확정의_차단은_빈_답으로_재시도하지_않습니다(
    caplog: pytest.LogCaptureFixture,
    kind: str,
) -> None:
    class Blocked(Model):
        def with_structured_output(self, schema: Any, **_: Any) -> RunnableLambda[Any, Any]:
            async def invoke(_: Any) -> dict[str, Any]:
                self.calls += 1
                return {
                    "raw": AIMessage(
                        content=[{"type": "refusal", "refusal": "private-provider-response"}]
                        if kind == "refusal"
                        else "private-provider-response",
                        response_metadata={"finish_reason": kind}
                        if kind == "content_filter"
                        else {"status": "completed"},
                    ),
                    "parsed": None,
                }

            return RunnableLambda(invoke)

    model = Blocked()
    with caplog.at_level(logging.INFO), pytest.raises(MeetingModelBlockedError):
        await _settler(model, call_site="agenda-final").settle_agendas(REQUEST, "run")
    errors = [r for r in caplog.records if r.levelno == logging.ERROR]
    metrics = next(
        r.getMessage() for r in caplog.records if "feature=agenda_settle " in r.getMessage()
    )
    assert (
        model.calls,
        len(errors),
        "private-provider-response" in caplog.text,
        "outcome=error" in metrics,
    ) == (1, 1, False, True)


def _reject(output: SettleOutput, request: SettleRequestDto) -> SettleAnswerDto:
    raise ValueError("읽을 수 없는 답")


@pytest.mark.parametrize(
    ("output", "reader", "reason"),
    [
        ({"agendas": "깨진 답", "members": []}, SettleOutput.to_answer, "parse_failed"),
        (EMPTY, SettleOutput.to_answer, "no_members"),
        (
            {**SETTLED, "members": [{"p": "P9", "agenda": 1}]},
            SettleOutput.to_answer,
            "unknown_proposals",
        ),
        (SETTLED, _reject, "reader_rejected"),
    ],
)
async def test_빈_답_로그에_버린_까닭이_남는다(
    caplog: pytest.LogCaptureFixture,
    output: dict[str, Any],
    reader: Callable[[SettleOutput, SettleRequestDto], SettleAnswerDto],
    reason: str,
) -> None:
    """모델이 정상 종료한 답을 왜 버렸는지 로그로 가를 수 있어야 합니다. 본문은 남기지 않습니다."""
    model = Model(output, output, output)
    with caplog.at_level(logging.WARNING):
        await _settler(model, answer_reader=reader).settle_agendas(REQUEST, "run")
    empty = [r.getMessage() for r in caplog.records if "안건 확정 빈 답" in r.getMessage()]
    assert empty[0] == f"안건 확정 빈 답: run_key=run attempt=1 reason={reason} output_tokens=None"


class _UsageModel(Model):
    """사용량을 싣는 응답을 줍니다. 빈 답 로그가 출력 토큰 수를 옮기는지 봅니다."""

    def __init__(self, usage: Any, *outputs: dict[str, Any]) -> None:
        super().__init__(*outputs)
        self.usage = usage

    def with_structured_output(self, schema: Any, **kwargs: Any) -> RunnableLambda[Any, Any]:
        async def invoke(_: Any) -> dict[str, Any]:
            raw = AIMessage(content="")
            raw.usage_metadata = self.usage
            return {"raw": raw, "parsed": self.outputs.pop(0)}

        return RunnableLambda(invoke)


@pytest.mark.parametrize(
    ("usage", "logged"),
    [
        ({"input_tokens": 10, "output_tokens": 2426, "total_tokens": 2436}, "2426"),
        (None, "None"),
    ],
)
async def test_빈_답_로그는_출력_토큰_수를_옮긴다(
    caplog: pytest.LogCaptureFixture, usage: Any, logged: str
) -> None:
    model = _UsageModel(usage, EMPTY, SETTLED)
    with caplog.at_level(logging.WARNING):
        await _settler(model).settle_agendas(REQUEST, "run")
    empty = [r.getMessage() for r in caplog.records if "안건 확정 빈 답" in r.getMessage()]
    assert empty == [
        f"안건 확정 빈 답: run_key=run attempt=1 reason=no_members output_tokens={logged}"
    ]
