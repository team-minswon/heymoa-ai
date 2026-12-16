"""기록 행을 기대값(`expect/`)에 대조한 판정을 봅니다.

기록은 대본 분류기로 adapter 를 실제로 돌려 만듭니다. 손으로 만든 사전은 기록 모양이 바뀌어도 통과합니다.
"""

from benchmarks.experiment.recording import Row
from benchmarks.grading.rule_checks import RuleCheck, Verdict
from benchmarks.live.checks import CheckRule, check_session
from benchmarks.live.expectations import (
    ExpectedEvent,
    ForbiddenSpan,
    SessionExpectation,
    load_expectation,
)
from heymoa.application.dto.live import ChangeDto, LiveSnapshotDto
from heymoa.domain.value_objects.proposals.change import CitationRole, Operation
from heymoa.domain.value_objects.proposals.proposal import ProposalKind
from tests.paths import DATASETS
from tests.unit.benchmarks.live.scripted import (
    LIVE_DATASET,
    Script,
    ScriptedClassifier,
    answer,
    cite,
    create,
    run_session,
    session_named,
    update,
)

EXPECT = DATASETS / "samples" / LIVE_DATASET / "expect"
DEPLOY = "syn-live-01-deploy-create"
RETRACT = "syn-live-09-selective-retract"
RESOLVE = "syn-live-11-resolve-two-results"


async def _checks(session_id: str, script: Script) -> tuple[RuleCheck, ...]:
    row = await run_session(session_named(session_id), ScriptedClassifier(script))
    return check_session(load_expectation(EXPECT / f"{session_id}.json"), row)


def _verdicts(checks: tuple[RuleCheck, ...], rule: CheckRule) -> list[Verdict]:
    return [check.verdict for check in checks if check.rule is rule]


def _deploy(decision: str, kind: ProposalKind = ProposalKind.DECISION) -> Script:
    def script(snapshot: LiveSnapshotDto) -> tuple[ChangeDto, ...]:
        if snapshot.from_sequence == 1:
            return (create(kind, decision, cite(snapshot, 3)),)
        return (
            create(
                ProposalKind.ACTION_ITEM,
                "스테이징용 롤백 스크립트를 9월 18일 오후 2시까지 만듭니다",
                cite(snapshot, 7),
            ),
            create(ProposalKind.ISSUE, "러너 토큰 만료로 스테이징 배포 불가", cite(snapshot, 9)),
        )

    return script


_DECISION = "이번 스프린트에는 스테이징 배포만 GitHub Actions로 자동화합니다"


async def test_기대_명제에_대응하면_통과다() -> None:
    checks = await _checks(DEPLOY, _deploy(_DECISION))
    assert _verdicts(checks, CheckRule.EVENT) == [Verdict.SATISFIED] * 3


async def test_must_mention_이_빠지면_위반이고_판정자_몫으로_표시한다() -> None:
    checks = await _checks(DEPLOY, _deploy("이번 스프린트에는 스테이징 배포만 자동화합니다"))
    first = next(check for check in checks if check.rule is CheckRule.EVENT)
    assert (first.verdict, first.needs_judge) == (Verdict.VIOLATION, True)


async def test_종류가_다르면_대응이_없어_위반이다() -> None:
    checks = await _checks(DEPLOY, _deploy(_DECISION, ProposalKind.INSIGHT))
    first = next(check for check in checks if check.rule is CheckRule.EVENT)
    assert (first.verdict, first.needs_judge) == (Verdict.VIOLATION, False)


async def test_forbid_규칙은_판정자_몫으로_미적용이다() -> None:
    checks = await _checks(DEPLOY, _deploy(_DECISION))
    assert _verdicts(checks, CheckRule.FORBID) == [Verdict.NOT_APPLIED]


async def test_reject_unexpected는_기대밖_추가산출을_위반으로_판정한다() -> None:
    expectation = load_expectation(EXPECT / f"{DEPLOY}.json")
    strict = expectation.model_copy(
        update={
            "forbid": tuple(
                ForbiddenSpan.model_validate(span.model_dump() | {"reject_unexpected": True})
                for span in expectation.forbid
            )
        }
    )

    def script(snapshot: LiveSnapshotDto) -> tuple[ChangeDto, ...]:
        expected = _deploy(_DECISION)(snapshot)
        if snapshot.from_sequence != 1:
            return expected
        extra = create(ProposalKind.INSIGHT, "기대값에 없는 별도 결론입니다", cite(snapshot, 4))
        return (*expected, extra)

    row = await run_session(session_named(DEPLOY), ScriptedClassifier(script))
    checks = check_session(strict, row)
    forbid = next(check for check in checks if check.rule is CheckRule.FORBID)
    assert forbid.verdict is Verdict.VIOLATION
    assert "기대 밖 산출" in forbid.reason


async def test_끝_상태가_기대와_같으면_통과다() -> None:
    checks = await _checks(DEPLOY, _deploy(_DECISION))
    assert _verdicts(checks, CheckRule.FINAL) == [Verdict.SATISFIED] * 3


async def test_끝_상태는_근사_원장에서_읽어_통과해도_판정자_몫으로_표시한다() -> None:
    """원장은 서버 적용 규칙의 근사라, 끝 상태 통과를 깨끗한 통과로 세면 근사를 정답처럼 읽습니다."""
    checks = await _checks(DEPLOY, _deploy(_DECISION))
    assert all(check.needs_judge for check in checks if check.rule is CheckRule.FINAL)


def _two_decisions(snapshot: LiveSnapshotDto) -> tuple[ChangeDto, ...]:
    return (
        create(ProposalKind.DECISION, "운영 배포 승인 두 명으로 정합니다", cite(snapshot, 2)),
        create(ProposalKind.DECISION, "금요일 운영 배포 허용합니다", cite(snapshot, 3)),
    )


def _retract_friday(operation: Operation, role: CitationRole) -> Script:
    def script(snapshot: LiveSnapshotDto) -> tuple[ChangeDto, ...]:
        if snapshot.from_sequence == 1:
            return _two_decisions(snapshot)
        friday = snapshot.proposals[1]
        citations = (cite(snapshot, 7, role), cite(snapshot, 3, CitationRole.REFERENCES))
        return (update(operation, friday, *citations, content=friday.content),)

    return script


async def test_철회를_따라가면_철회_사건이_통과다() -> None:
    checks = await _checks(RETRACT, _retract_friday(Operation.RETRACT, CitationRole.RETRACTS))
    assert _verdicts(checks, CheckRule.EVENT)[-1] is Verdict.SATISFIED


async def test_철회를_따라가면_끝_상태가_통과다() -> None:
    checks = await _checks(RETRACT, _retract_friday(Operation.RETRACT, CitationRole.RETRACTS))
    assert _verdicts(checks, CheckRule.FINAL) == [Verdict.SATISFIED, Verdict.SATISFIED]


async def test_연산이_다르면_위반이다() -> None:
    checks = await _checks(RETRACT, _retract_friday(Operation.AMEND, CitationRole.SUPPORTS))
    last = [check for check in checks if check.rule is CheckRule.EVENT][-1]
    assert "연산" in last.reason


async def test_연산이_받지_않는_인용_역할이면_위반이다() -> None:
    checks = await _checks(RETRACT, _retract_friday(Operation.RETRACT, CitationRole.SUPPORTS))
    last = [check for check in checks if check.rule is CheckRule.EVENT][-1]
    assert "역할 조합" in last.reason


async def test_철회가_없으면_끝_상태가_위반이다() -> None:
    def script(snapshot: LiveSnapshotDto) -> tuple[ChangeDto, ...]:
        return _two_decisions(snapshot) if snapshot.from_sequence == 1 else ()

    checks = await _checks(RETRACT, script)
    assert _verdicts(checks, CheckRule.FINAL) == [Verdict.SATISFIED, Verdict.VIOLATION]


def _resolve(snapshot: LiveSnapshotDto) -> tuple[ChangeDto, ...]:
    if snapshot.from_sequence == 1:
        question = "배포 뒤 롤백 실행과 지표 관찰의 담당과 시간은 누구·언제인가요"
        return (create(ProposalKind.QUESTION, question, cite(snapshot, 2)),)
    return (
        answer(
            snapshot.proposals[0],
            (
                ProposalKind.ACTION_ITEM,
                "서연이 롤백 실행을 9월 18일 오후 3시부터 3시 30분에 맡습니다",
                cite(snapshot, 7),
            ),
            (
                ProposalKind.ACTION_ITEM,
                "도윤이 결제 지표 관찰을 9월 18일 오후 3시부터 3시 30분에 맡습니다",
                cite(snapshot, 7),
            ),
        ),
    )


async def test_질문의_답을_따라가면_끝_상태가_전부_통과다() -> None:
    checks = await _checks(RESOLVE, _resolve)
    assert _verdicts(checks, CheckRule.FINAL) == [Verdict.SATISFIED] * 3


async def test_케이스가_실패한_기록은_전부_미적용이다() -> None:
    row: Row = {"ok": False, "error": "RuntimeError: 게이트웨이"}
    checks = check_session(load_expectation(EXPECT / f"{DEPLOY}.json"), row)
    assert {check.verdict for check in checks} == {Verdict.NOT_APPLIED}


async def test_원장_기록이_없는_옛_기록은_전부_미적용이다() -> None:
    row: Row = {"ok": True, "batches": [{"from": 1, "to": 6, "changes": [], "drops": 0}]}
    checks = check_session(load_expectation(EXPECT / f"{DEPLOY}.json"), row)
    assert {check.verdict for check in checks} == {Verdict.NOT_APPLIED}


def _merged_expectation() -> SessionExpectation:
    """3번에서 세우고 5번에서 고친 결정입니다. 6줄 배치 하나에 두 변화가 들어갑니다."""
    deploy = load_expectation(EXPECT / f"{DEPLOY}.json")
    created = deploy.events[0]
    corrected = ExpectedEvent.model_validate(
        created.model_dump()
        | {
            "at_sequence": 5,
            "operation": "CORRECT",
            "must_mention": ["다음 스프린트"],
            "citations": [{"sequence": 5, "role": "REFUTES"}],
        }
    )
    return deploy.model_copy(update={"events": (created, corrected), "final": ()})


async def test_한_배치에_합쳐진_변화는_최종_상태로_대조한다() -> None:
    def script(snapshot: LiveSnapshotDto) -> tuple[ChangeDto, ...]:
        if snapshot.from_sequence != 1:
            return ()
        content = "다음 스프린트에 스테이징 배포만 GitHub Actions로 자동화합니다"
        return (create(ProposalKind.DECISION, content, cite(snapshot, 3), cite(snapshot, 5)),)

    row = await run_session(session_named(DEPLOY), ScriptedClassifier(script))
    checks = check_session(_merged_expectation(), row)
    assert _verdicts(checks, CheckRule.EVENT) == [Verdict.SATISFIED]
