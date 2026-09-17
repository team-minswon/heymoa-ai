from heymoa.application.services.relations.answers import RejectionReason, resolve_answers
from heymoa.application.services.relations.candidates import build_questions
from heymoa.domain.value_objects.proposal import ProposalKind
from heymoa.infrastructure.policies.loading import load_policies

_KINDS = {
    "insight": ProposalKind.INSIGHT,
    "decision": ProposalKind.DECISION,
    "issue": ProposalKind.ISSUE,
    "report": ProposalKind.STATUS_REPORT,
}
_POLICY = load_policies().relations


def _resolve(source: str, answers: dict[str, list[int]], candidates: list[str]):  # type: ignore[no-untyped-def]
    kind = _KINDS[source]
    questions = build_questions(kind, candidates, _KINDS, _POLICY)
    return resolve_answers(source, kind, questions, answers, _KINDS, _POLICY)


def test_질문_밖의_번호는_버립니다() -> None:
    result = _resolve("insight", {"EXPLAINS": [4]}, ["issue"])
    assert [item.reason for item in result.rejections] == [RejectionReason.UNKNOWN_CANDIDATE]


def test_이슈에_원인_설명과_대응이_겹치면_원인_설명을_남깁니다() -> None:
    result = _resolve("insight", {"EXPLAINS": [1], "ADDRESSES": [1]}, ["issue"])
    assert [edge.kind for edge in result.edges] == ["EXPLAINS"]


def test_지지와_반박이_겹치면_둘_다_보류합니다() -> None:
    result = _resolve("insight", {"SUPPORTS": [1], "CHALLENGES": [1]}, ["decision"])
    assert {item.reason for item in result.rejections} == {RejectionReason.PAIR_REVIEW}


def test_현황이_결정의_진행이면서_근거면_둘_다_남깁니다() -> None:
    result = _resolve("report", {"SUPPORTS": [1], "UPDATES": [1]}, ["decision"])
    assert {edge.kind for edge in result.edges} == {"SUPPORTS", "UPDATES"}


def test_기존_관계와_겹쳐_보류하면_기존_관계도_재확인합니다() -> None:
    questions = build_questions(ProposalKind.INSIGHT, ["decision"], _KINDS, _POLICY)
    result = resolve_answers(
        "insight",
        ProposalKind.INSIGHT,
        questions,
        {"CHALLENGES": [1]},
        _KINDS,
        _POLICY,
        {"decision": frozenset({"SUPPORTS"})},
    )
    assert [edge.kind for edge in result.recheck] == ["SUPPORTS"]


def test_기존_관계가_우선이면_새_답을_버립니다() -> None:
    questions = build_questions(ProposalKind.INSIGHT, ["issue"], _KINDS, _POLICY)
    result = resolve_answers(
        "insight",
        ProposalKind.INSIGHT,
        questions,
        {"ADDRESSES": [1]},
        _KINDS,
        _POLICY,
        {"issue": frozenset({"EXPLAINS"})},
    )
    assert (result.edges, result.recheck) == ((), ())
