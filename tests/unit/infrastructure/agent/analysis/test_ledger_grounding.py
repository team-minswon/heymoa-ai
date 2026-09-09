"""원장이 근거로 실리고, 모델이 답한 번호가 채택 출처로 되돌아오는 자리입니다."""

from heymoa.application.identifiers.ordinals import OrdinalTable
from heymoa.domain.entities.analysis import SourceCandidate
from heymoa.infrastructure.agent.analysis.runtime import AnalysisContext
from heymoa.infrastructure.agent.analysis.section import _adopted_candidates, _source_messages
from heymoa.infrastructure.agent.analysis.state import LEDGER, TRANSCRIPT, AnalysisState
from heymoa.infrastructure.observability import ANALYSIS, TurnMetrics

ONE = SourceCandidate(candidate_id="01JCAND000001", revision=1)
TWO = SourceCandidate(candidate_id="01JCAND000002", revision=2)


def _context() -> AnalysisContext:
    return AnalysisContext(
        run_key="01JRUN0000001",
        metrics=TurnMetrics(feature=ANALYSIS, run_key="01JRUN0000001"),
        candidates=OrdinalTable((ONE, TWO)),
    )


def test_원장이_없으면_근거가_전사_하나다() -> None:
    """실시간 lane이 안 켜진 회의도 지금과 똑같이 분석됩니다."""
    state: AnalysisState = {TRANSCRIPT: "[1] 목요일에 배포하자"}

    assert len(_source_messages(state)) == 1


def test_원장이_있으면_전사_뒤에_붙는다() -> None:
    """섹션마다 같은 것이라 셋이 캐시 접두사를 그대로 나눠 씁니다."""
    state: AnalysisState = {TRANSCRIPT: "[1] 목요일에 배포하자", LEDGER: "[C1] (DECISION) …"}

    assert _source_messages(state)[1].content == "[C1] (DECISION) …"


def test_모든_섹션이_같은_원장을_전사_뒤에_받는다() -> None:
    """원장은 모든 섹션의 보조 입력이고 전사-only 비교가 정본 보존을 맡습니다."""
    state: AnalysisState = {TRANSCRIPT: "[1] 결정", LEDGER: "[C1] (DECISION) 후보"}

    sources = _source_messages(state)

    assert [message.content for message in sources] == [state[TRANSCRIPT], state[LEDGER]]


def test_번호를_후보_열쇠로_되돌린다() -> None:
    assert _adopted_candidates([2], _context()) == (TWO,)


def test_원장에_없는_번호는_버린다() -> None:
    """원장을 안 실은 실행에서도 모델은 번호를 지어냅니다. 그대로 보내면 없는 링크가 저장됩니다."""
    assert _adopted_candidates([9], _context()) == ()


def test_같은_번호를_두_번_대면_한_번만_남긴다() -> None:
    assert _adopted_candidates([1, 1], _context()) == (ONE,)


def test_모델이_답한_순서가_아니라_원장_순서로_낸다() -> None:
    """모델 순서를 쓰면 같은 입력에서 순서가 흔들려 server가 링크를 비교할 수 없습니다."""
    assert _adopted_candidates([2, 1], _context()) == (ONE, TWO)


def test_실제로_전송되는_스키마가_채택_출처를_필수로_싣는다() -> None:
    """**기본값을 두면 이 자리에서 빠지고 실제 호출이 400입니다.**

    스트리밍 분기가 `schema.model_json_schema()`를 쓰는데 pydantic은 기본값이 있는 필드를
    `required`에서 뺍니다. provider는 strict 모드에서 모든 키가 `required`에 있기를 요구해
    `text.format.schema`를 거절합니다. 관측한 문구는
    `'required' is required to be supplied and to be an array including every key in properties.
    Missing 'source_candidates'` 입니다.

    SDK의 `type_to_response_format_param`은 required로 정규화하지만 **그 경로는 안 탑니다.**
    그래서 그 함수로 재면 초록이고 실제 호출만 빨개집니다.
    """
    from langchain_core.messages import HumanMessage
    from langchain_openai import ChatOpenAI

    from heymoa.application.policies.sections import AnalysisLimits
    from heymoa.infrastructure.agent.analysis.section import section_schema

    limits = AnalysisLimits(retry=0, timeout_seconds=5, max_items=5, max_evidence=3)
    model = ChatOpenAI(model="gpt-5.6-luna", api_key="not-called", use_responses_api=True)

    payload = model._get_request_payload(  # noqa: SLF001 — 전송 직전 모양을 봐야 합니다
        [HumanMessage("x")],
        response_format=section_schema(limits),
        stream=True,
    )

    sent = payload["text"]["format"]["schema"]["$defs"]["Item"]["required"]
    assert "source_candidates" in sent
