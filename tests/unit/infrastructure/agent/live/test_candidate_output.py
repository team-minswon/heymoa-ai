from typing import Any, cast

from heymoa.infrastructure.agent.live.model_io.candidate_output import (
    RawCandidateOutput,
    build_candidate_output_schema,
    parse_candidate_output,
)


def _schema() -> dict[str, Any]:
    return build_candidate_output_schema(40, 12, 7, 40)


def _defs(name: str) -> dict[str, Any]:
    return cast(dict[str, Any], _schema()["schema"]["$defs"][name]["properties"])


def _qualifier() -> dict[str, str | None]:
    return {
        "subject": "민",
        "action_or_state": "배포한다",
        "target": "API",
        "modality": "확정",
        "condition": None,
        "time": "금요일",
        "scope": None,
    }


def _draft(**extra: object) -> dict[str, object]:
    draft: dict[str, object] = {
        "ordinal": 1,
        "cluster": 1,
        "verdict": "ACCEPT",
        "reason": None,
        "kind": "ACTION_ITEM",
        "content": "민이 API를 금요일에 배포한다",
        "qualifier": _qualifier(),
        "evidence": [{"line": 2, "role": "SUPPORTS"}],
        "references": [1],
    }
    draft.update(extra)
    return draft


def _transition(**extra: object) -> dict[str, object]:
    transition: dict[str, object] = {
        "group": 1,
        "result": 1,
        "drafts": [1],
        "operation": "CREATE",
        "target": None,
        "expected_target_revision": None,
    }
    transition.update(extra)
    return transition


def _parse(
    *,
    drafts: list[dict[str, object]] | None = None,
    transitions: list[dict[str, object]] | None = None,
) -> Any:
    raw = RawCandidateOutput.model_validate(
        {
            "clusters": [
                {
                    "ordinal": 1,
                    "batch_lines": [2],
                    "window_lines": [1],
                    "role": "PROPOSITION_CANDIDATE",
                }
            ],
            "drafts": drafts if drafts is not None else [_draft()],
            "transitions": transitions if transitions is not None else [_transition()],
        }
    )
    return parse_candidate_output(raw)


def test_schema는_cycle_값이_아니라_정책_상한에만_의존한다() -> None:
    first, second = _schema(), _schema()

    assert first == second
    assert first is not second
    assert _defs("Evidence")["line"]["enum"] == list(range(1, 41))


def test_새_draft_kind에서_안건과_질의를_표현할_수_없다() -> None:
    kinds = _defs("Draft")["kind"]["enum"]

    assert kinds == ["DECISION", "ACTION_ITEM", "ISSUE", "STATUS_REPORT", "INSIGHT", None]
    assert not {"AGENDA", "QUESTION"} & set(kinds)


def test_ACCEPT는_명제와_직접_근거가_모두_있어야_한다() -> None:
    parsed = _parse(drafts=[_draft(evidence=[]), _draft(ordinal=2)])

    assert [draft.ordinal for draft in parsed.drafts] == [2]
    assert [item.section for item in parsed.dropped] == ["drafts", "transitions"]


def test_ABSTAIN은_사유만_남기고_명제를_만들지_않는다() -> None:
    abstain = _draft(verdict="ABSTAIN", reason="AMBIGUOUS_ACCEPTANCE", kind=None, content=None)

    assert _parse(drafts=[abstain], transitions=[]).drafts[0].verdict == "ABSTAIN"
    assert len(_parse(drafts=[abstain], transitions=[]).dropped) == 0


def test_ABSTAIN에_명제를_실으면_해당_항목만_버린다() -> None:
    invalid = _draft(verdict="ABSTAIN", reason="AMBIGUOUS_TARGET")
    valid = _draft(ordinal=2)

    parsed = _parse(drafts=[invalid, valid])

    assert [draft.ordinal for draft in parsed.drafts] == [2]
    assert [item.section for item in parsed.dropped] == ["drafts", "transitions"]


def test_ABSTAIN과_REJECT의_사유를_서로_바꾸면_버린다() -> None:
    abstain = _draft(verdict="ABSTAIN", reason="NOISE", kind=None, content=None)
    reject = _draft(
        ordinal=2,
        verdict="REJECT",
        reason="AMBIGUOUS_TARGET",
        kind=None,
        content=None,
    )

    parsed = _parse(drafts=[abstain, reject], transitions=[])

    assert parsed.drafts == ()


def test_ACTION_ITEM은_담당_행동_대상이_모두_있어야_한다() -> None:
    qualifier = _qualifier() | {"subject": None}

    parsed = _parse(drafts=[_draft(qualifier=qualifier)])

    assert parsed.drafts == ()
    assert [item.section for item in parsed.dropped] == ["drafts", "transitions"]


def test_CREATE는_target을_가질_수_없다() -> None:
    parsed = _parse(transitions=[_transition(target=1, expected_target_revision=3)])

    assert parsed.transitions == ()
    assert [item.section for item in parsed.dropped] == ["transitions"]


def test_기존_명제_전이는_target과_revision이_모두_필요하다() -> None:
    invalid = _transition(operation="CORRECT", target=1)
    valid = _transition(
        group=2,
        result=2,
        drafts=[2],
        operation="CORRECT",
        target=1,
        expected_target_revision=4,
    )

    parsed = _parse(drafts=[_draft(), _draft(ordinal=2)], transitions=[invalid, valid])

    assert [transition.group for transition in parsed.transitions] == [2]
    assert len(parsed.dropped) == 1


def test_수렴과_분배_topology를_지역_번호로_표현한다() -> None:
    converge = _transition(drafts=[1, 2])
    distribute = _transition(group=2, result=2, drafts=[2])

    parsed = _parse(drafts=[_draft(), _draft(ordinal=2)], transitions=[converge, distribute])

    assert [transition.drafts for transition in parsed.transitions] == [[1, 2], [2]]


def test_transition_result는_같은_transition의_ACCEPT_draft이다() -> None:
    parsed = _parse(
        drafts=[_draft(), _draft(ordinal=2)],
        transitions=[_transition(result=2, drafts=[1])],
    )

    assert parsed.transitions == ()


def test_transition은_존재하는_ACCEPT_draft만_가리킨다() -> None:
    parsed = _parse(transitions=[_transition(drafts=[7])])

    assert parsed.transitions == ()


def test_불완전한_action_group만_버리고_독립_group은_유지한다() -> None:
    invalid = _transition(group=1, result=1, drafts=[7])
    same_group = _transition(group=1, result=2)
    independent = _transition(group=2, result=1)

    parsed = _parse(transitions=[invalid, same_group, independent])

    assert [(item.group, item.result) for item in parsed.transitions] == [(2, 1)]


def test_schema에서_실패한_transition의_action_group도_전부_버린다() -> None:
    malformed = _transition(group=1, result=2, drafts=[])
    same_group = _transition(group=1)
    independent = _transition(group=2)

    parsed = _parse(transitions=[malformed, same_group, independent])

    assert [(item.group, item.result) for item in parsed.transitions] == [(2, 1)]


def test_group을_읽을_수_없는_transition은_모든_transition을_막는다() -> None:
    malformed = _transition(group="알 수 없음", drafts=[])

    parsed = _parse(transitions=[malformed, _transition(group=2)])

    assert parsed.transitions == ()


def test_schema와_parser의_문자열_길이_계약이_같다() -> None:
    draft = _defs("Draft")
    qualifier = _defs("Qualifier")

    assert draft["content"] == {"type": ["string", "null"], "minLength": 1, "maxLength": 500}
    assert all(
        field == {"type": ["string", "null"], "minLength": 1, "maxLength": 500}
        for field in qualifier.values()
    )


def test_draft의_cluster가_없으면_draft와_transition을_모두_버린다() -> None:
    parsed = _parse(drafts=[_draft(cluster=7)])

    assert [item.section for item in parsed.dropped] == ["drafts", "transitions"]


def test_ACCEPT는_proposition_candidate_cluster에서만_나온다() -> None:
    raw = RawCandidateOutput.model_validate(
        {
            "clusters": [
                {
                    "ordinal": 1,
                    "batch_lines": [2],
                    "window_lines": [1],
                    "role": "NOISE",
                }
            ],
            "drafts": [_draft()],
            "transitions": [_transition()],
        }
    )

    parsed = parse_candidate_output(raw)

    assert parsed.drafts == ()
    assert parsed.transitions == ()


def test_draft의_근거는_자기_cluster_범위에_있어야_한다() -> None:
    parsed = _parse(drafts=[_draft(evidence=[{"line": 1, "role": "SUPPORTS"}])])

    assert parsed.drafts == ()
    assert parsed.transitions == ()


def test_draft의_reference는_자기_cluster_범위에_있어야_한다() -> None:
    parsed = _parse(drafts=[_draft(references=[2])])

    assert parsed.drafts == ()
    assert parsed.transitions == ()


def test_중복_ordinal은_번호를_임의로_재해석하지_않는다() -> None:
    parsed = _parse(drafts=[_draft(), _draft()])

    assert [item.section for item in parsed.dropped] == ["drafts", "drafts", "transitions"]
