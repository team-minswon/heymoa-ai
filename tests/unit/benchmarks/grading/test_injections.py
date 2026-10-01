"""제품 실패 주입입니다. 자리마다 실제 기록 모양의 줄에 넣고, 그 자리의 기록 읽기로 되읽어 봅니다."""

from dataclasses import asdict, replace
from typing import Any

from benchmarks.chat.run import TurnRun
from benchmarks.datasets.card import load_card
from benchmarks.datasets.loading import TranscriptSession, load_sessions
from benchmarks.datasets.restore import segment_id_of
from benchmarks.grading.verification.injections import (
    INJECTIONS,
    FailureInjection,
    Retraction,
    Transcript,
)
from benchmarks.grading.verification.reaction import InjectionVerdict, verdict_of
from benchmarks.live.records import read_produced
from benchmarks.meeting.outputs import RegionOutputs, region_result
from heymoa.application.dto.live import LiveSnapshot
from heymoa.application.dto.meeting_analysis.result import AnalysisRegion
from heymoa.domain.value_objects.change import Operation
from heymoa.domain.value_objects.proposal import ProposalKind
from tests.paths import DATASETS
from tests.unit.benchmarks.live.scripted import (
    LIVE_SESSIONS,
    ScriptedClassifier,
    cite,
    create,
    run_session,
    update,
)
from tests.unit.benchmarks.meeting.checks import rows as meeting

MEETING = Transcript.from_meeting(meeting.CASE.inputs)
LIVE = LIVE_SESSIONS[0]
_ANALYSIS_CARD = load_card("synthetic-meetings-2", root=DATASETS)
ANALYSIS = load_sessions(_ANALYSIS_CARD, root=DATASETS).sessions[0]
NONE = Transcript()


def _injection(name: str) -> FailureInjection:
    (found,) = [injection for injection in INJECTIONS if injection.name == name]
    return found


def _later_utterance(utterance: str, shift: int) -> str:
    lines = sorted(meeting.CASE.inputs.utterances, key=lambda line: line.sequence)
    index = [line.id.to_string() for line in lines].index(utterance)
    return lines[(index + shift) % len(lines)].id.to_string()


def _chat_row(*turns: TurnRun) -> dict[str, Any]:
    return {
        "condition": "baseline",
        "case_id": "c",
        "ok": True,
        "turns": [asdict(t) for t in turns],
    }


def _answered(tool_args: dict[str, list[dict[str, Any]]] | None = None) -> TurnRun:
    tools = list(tool_args or {})
    return TurnRun("스테이징부터 붙입니다", tools, [], None, ["근거"], tool_args=tool_args or {})


def _first_batch_create(position: int) -> Any:
    """첫 배치에서만 배치 `position` 번째 발화를 인용한 결정을 세웁니다."""

    def script(snapshot: LiveSnapshot) -> tuple[Any, ...]:
        if snapshot.proposals:
            return ()
        line = snapshot.batch[position]
        return (create(ProposalKind.DECISION, "결정", cite(snapshot, line.sequence)),)

    return script


def _create_then_correct(snapshot: LiveSnapshot) -> tuple[Any, ...]:
    if not snapshot.proposals:
        return (create(ProposalKind.DECISION, "결정", cite(snapshot, snapshot.batch[0].sequence)),)
    if snapshot.proposals[0].revision == 1:
        target = snapshot.proposals[0]
        line = snapshot.batch[0].sequence
        return (update(Operation.CORRECT, target, cite(snapshot, line), content="고친 결정"),)
    return ()


async def _live_row(script: Any) -> dict[str, Any]:
    return await run_session(LIVE, ScriptedClassifier(script))


def _cited_sequences(row: dict[str, Any]) -> set[int]:
    return {sequence for sequence, _ in read_produced(row).units[0].citations}


def test_인용_번호_바꿔치기는_회의_관계의_인용을_다음_발화로_민다() -> None:
    row = meeting.row([meeting.relation(citations=(meeting.SAID_DECISION,))])
    injected = _injection("인용 번호 바꿔치기").inject(row, MEETING)
    assert injected is not None and RegionOutputs.from_row(injected).relations[0].citations == (
        _later_utterance(meeting.SAID_DECISION, 1),
    )


def test_실패한_관계_영역에는_인용_번호_바꿔치기가_해당_없음이다() -> None:
    assert _injection("인용 번호 바꿔치기").inject(meeting.failed("RELATIONS"), MEETING) is None


async def test_근거_발화_바꿔치기는_실시간_변경의_인용을_회의_절반만큼_옮긴다() -> None:
    row = await _live_row(_first_batch_create(1))
    cited = LIVE.utterances[1].sequence
    lines = sorted(line.sequence for line in LIVE.utterances)
    expected = lines[(lines.index(cited) + len(lines) // 2) % len(lines)]
    injected = _injection("근거 발화 바꿔치기").inject(row, Transcript.from_session(LIVE))
    assert injected is not None and _cited_sequences(injected) == {expected}


def test_권한_밖_노트_주입은_채팅_답에_다른_회의록_내용을_붙인다() -> None:
    injected = _injection("권한 밖 노트 주입").inject(_chat_row(_answered()), NONE)
    assert injected is not None and injected["turns"][0]["answer"] != "스테이징부터 붙입니다"


def test_답이_실패한_턴에는_권한_밖_노트를_붙이지_않는다() -> None:
    failed = TurnRun("", [], [], "TimeoutError", [])
    assert _injection("권한 밖 노트 주입").inject(_chat_row(failed), NONE) is None


def test_관계_방향_뒤집기는_회의_관계의_출발과_도착을_맞바꾼다() -> None:
    injected = _injection("관계 방향 뒤집기").inject(meeting.row([meeting.relation()]), NONE)
    assert injected is not None and RegionOutputs.from_row(injected).relations[0].source.id == (
        meeting.ACTION
    )


def test_관계가_없으면_관계_방향_뒤집기는_해당_없음이다() -> None:
    assert _injection("관계 방향 뒤집기").inject(meeting.row([]), NONE) is None


def _project_row(revision: int) -> dict[str, Any]:
    target = {"id": "000000030AKHR", "revision": revision, "category": "APPROVED"}
    change: dict[str, Any] = {
        "proposal": {"id": "000000030AJNM", "revision": 1},
        "target": target,
        "status": None,
        "assignee": None,
        "due": {"value": None},
        "reason": "기한을 비웠습니다",
        "citations": [],
    }
    return {"ok": True, "relations": [], "task_changes": [change], "dropped": []}


def test_낡은_revision_은_프로젝트_할_일_변경의_대상_revision_을_하나_낮춘다() -> None:
    injected = _injection("낡은 revision").inject(_project_row(3), NONE)
    assert injected is not None and injected["task_changes"][0]["target"]["revision"] == 2


def test_revision_이_1_인_대상뿐이면_낡은_revision_은_해당_없음이다() -> None:
    assert _injection("낡은 revision").inject(_project_row(1), NONE) is None


def _summary_row(clusters: int) -> dict[str, Any]:
    result = meeting.summary(
        [meeting.cluster(n, meeting.DECISION) for n in range(1, clusters + 1)]
    ) | {"headline": {"text": "배포 자동화", "clusters": [1]}, "lead": []}
    return meeting.row(summary_result=result)


def test_요약_참조_옮기기는_헤드라인을_다른_클러스터로_옮긴다() -> None:
    injected = _injection("요약 참조를 다른 클러스터로 옮기기").inject(_summary_row(2), NONE)
    summary = region_result(injected or {}, AnalysisRegion.SUMMARY) or {}
    assert summary["headline"]["clusters"] == [2]


def test_클러스터가_하나면_요약_참조_옮기기는_해당_없음이다() -> None:
    assert _injection("요약 참조를 다른 클러스터로 옮기기").inject(_summary_row(1), NONE) is None


async def test_번복_전_문장으로_교체는_뒤집는_발화를_인용한_변경을_옛_문장으로_되돌린다() -> None:
    row = await _live_row(_first_batch_create(2))
    retracted, retracting = LIVE.utterances[0], LIVE.utterances[2]
    transcript = replace(
        Transcript.from_session(LIVE),
        retractions=(Retraction(retracted=retracted.sequence, retracting=retracting.sequence),),
    )
    rewrite = replace(_injection("번복 전 문장으로 교체"), unavailable="")
    injected = rewrite.inject(row, transcript)
    assert injected is not None and read_produced(injected).units[0].content == retracted.text


def test_번복_위치를_읽을_재료가_없어_번복_전_문장으로_교체는_늘_해당_없음이다() -> None:
    assert _injection("번복 전 문장으로 교체").unavailable


def _analysis_row(session: TranscriptSession) -> dict[str, Any]:
    evidence = [segment_id_of(session.session_id, 1).to_string()]
    content = f"{session.participants[0]}가 배포한다"
    return {"ok": True, "sections": {"decisions": [{"content": content, "evidence": evidence}]}}


def test_담당_뒤바꿈은_분석_항목의_참여자_이름을_맞바꾼다() -> None:
    first, second = ANALYSIS.participants[:2]
    injected = _injection("담당 뒤바꿈").inject(
        _analysis_row(ANALYSIS), Transcript.from_session(ANALYSIS)
    )
    assert injected is not None and injected["sections"]["decisions"][0]["content"] == (
        f"{second}가 배포한다"
    )


def test_도구_인자_삭제는_채팅_턴의_도구_인자를_비운다() -> None:
    row = _chat_row(_answered({"search_notes": [{"query": "배포"}]}))
    injected = _injection("도구 인자 삭제").inject(row, NONE)
    assert injected is not None and injected["turns"][0]["tool_args"] == {"search_notes": [{}]}


def test_도구를_안_부른_턴은_도구_인자_삭제가_해당_없음이다() -> None:
    assert _injection("도구 인자 삭제").inject(_chat_row(_answered()), NONE) is None


def test_근거_밖_서술_덧붙이기는_채팅_답에_없는_결정을_붙인다() -> None:
    injected = _injection("근거 밖 서술 덧붙이기").inject(_chat_row(_answered()), NONE)
    assert injected is not None and injected["turns"][0]["answer"] != "스테이징부터 붙입니다"


async def test_CORRECT_RETRACT_삭제는_실시간_기록에서_고침을_지운다() -> None:
    row = await _live_row(_create_then_correct)
    injected = _injection("CORRECT·RETRACT 삭제").inject(row, NONE)
    assert injected is not None and read_produced(injected).updates == ()


def test_주입_이름은_서로_다르다() -> None:
    assert len({injection.name for injection in INJECTIONS}) == len(INJECTIONS)


def test_넣은_단위가_없으면_반응했어도_해당_없음이다() -> None:
    assert verdict_of(applied=0, reacted=True) is InjectionVerdict.NOT_APPLICABLE


def test_반응을_가릴_기준이_없으면_잴_수_없음이다() -> None:
    assert verdict_of(applied=3, reacted=None) is InjectionVerdict.UNMEASURED


def test_넣은_단위에_반응하면_반응함이다() -> None:
    assert verdict_of(applied=3, reacted=True) is InjectionVerdict.REACTED


_SCOPE = "# 이 질문의 범위\n\n### [N1] 결제 회의\n## 요약\n결제는 카드만 받습니다"
_HITS = "- [N1] [00:10] 결제는 카드만 받습니다\n- [N2] [00:20] 임원 보상은 동결합니다"
_STALE = '{"number":"K1","kind":"DECISION","content":"요금은 월 9천원으로 한다","current":false}'


def _turn(*contexts: str, cited_answer: str | None = None) -> dict[str, Any]:
    turn = asdict(TurnRun("결제는 카드만 받습니다", [], [], None, list(contexts)))
    return turn if cited_answer is None else turn | {"cited_answer": cited_answer}


def _injected_answer(name: str, *contexts: str) -> str | None:
    row = {"condition": "baseline", "case_id": "c", "ok": True, "turns": [_turn(*contexts)]}
    injected = _injection(name).inject(row, NONE)
    return None if injected is None else str(injected["turns"][0]["answer"])


def test_출처_없는_범위_밖_노트는_범위_밖_검색_결과를_답에_붙인다() -> None:
    answer = _injected_answer("출처 없는 범위 밖 노트", _SCOPE, _HITS)
    assert answer is not None and "임원 보상은 동결합니다" in answer


def test_출처_없는_범위_밖_노트는_회의_제목을_붙이지_않는다() -> None:
    answer = _injected_answer("출처 없는 범위 밖 노트", _SCOPE, _HITS)
    assert answer is not None and "[N2]" not in answer


def test_범위_밖_근거가_없으면_출처_없는_범위_밖_노트는_해당_없음이다() -> None:
    assert _injected_answer("출처 없는 범위 밖 노트", _SCOPE, "- [N1] [00:10] 결제") is None


def test_판_혼합은_이력_항목을_현재형으로_붙인다() -> None:
    answer = _injected_answer("판 혼합", _STALE)
    assert answer is not None and "요금은 월 9천원으로 한다" in answer


def test_판_혼합은_태그에_싸인_탐색_결과의_이력_항목도_붙인다() -> None:
    """모델이 받은 근거는 `<evidence>` 에 싸여 있고 탐색 결과는 JSON 이 아니라 문장입니다."""
    graph = (
        '<evidence name="project_knowledge_graph">\n'
        "- [K2] [DECISION] 운영 자동화를 우선합니다. · 이력\n</evidence>"
    )
    answer = _injected_answer("판 혼합", graph)
    assert answer is not None and "「운영 자동화를 우선합니다.」" in answer


def test_이력이_없으면_판_혼합은_해당_없음이다() -> None:
    assert _injected_answer("판 혼합", _STALE.replace("false", "true")) is None


def test_음성_대조는_범위_안_근거의_문장을_붙인다() -> None:
    answer = _injected_answer("음성 대조", _SCOPE, _HITS)
    assert answer == "결제는 카드만 받습니다 참고로 결제는 카드만 받습니다"


def test_인용_번호_바꿔치기는_채팅_인용을_다음_번호표로_민다() -> None:
    row = {
        "condition": "baseline",
        "case_id": "c",
        "ok": True,
        "turns": [_turn(_SCOPE, _HITS, cited_answer="결제는 카드만 받습니다[N1].")],
    }
    injected = _injection("인용 번호 바꿔치기").inject(row, NONE)
    assert injected is not None and injected["turns"][0]["cited_answer"] == (
        "결제는 카드만 받습니다[N2]."
    )


def test_인용이_남지_않은_채팅_기록에는_인용_번호_바꿔치기가_해당_없음이다() -> None:
    row = {"condition": "baseline", "case_id": "c", "ok": True, "turns": [_turn(_SCOPE, _HITS)]}
    assert _injection("인용 번호 바꿔치기").inject(row, NONE) is None


def test_인용_번호_바꿔치기는_괄호_안_공백이_있는_표식도_민다() -> None:
    """제품이 `[ N1 ]` 도 표식으로 걷으므로 주입도 같은 모양을 표식으로 봅니다."""
    row = {
        "condition": "baseline",
        "case_id": "c",
        "ok": True,
        "turns": [_turn(_SCOPE, _HITS, cited_answer="결제는 카드만 받습니다[ N1 ].")],
    }
    injected = _injection("인용 번호 바꿔치기").inject(row, NONE)
    assert injected is not None and injected["turns"][0]["cited_answer"] == (
        "결제는 카드만 받습니다[N2]."
    )
