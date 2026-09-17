import json
from dataclasses import replace
from pathlib import Path

import pytest

from benchmarks.retrieval.relation import Proposition
from benchmarks.retrieval.relation_assembly import (
    POST_RULES,
    AssembledCall,
    NewProposition,
    assemble,
    postprocess,
)
from benchmarks.retrieval.relation_rules import (
    POST_RULE_NAMES,
    RULES_PATH,
    RuleSet,
    default_rule_set,
    load_rule_set,
)

pytestmark = pytest.mark.benchmark

_PROPOSITIONS = {
    "decision": Proposition("decision", "DECISION", "캐시를 S3에 둡니다."),
    "issue": Proposition("issue", "ISSUE", "배포가 간헐적으로 실패합니다."),
    "insight": Proposition("insight", "INSIGHT", "빌드가 18분 걸립니다."),
}
_KINDS = {key: item.kind for key, item in _PROPOSITIONS.items()}
_ACTION = NewProposition("new", "ACTION_ITEM", "시드를 추가합니다.", "시드 넣을게요.")
_INSIGHT = NewProposition(
    "new", "INSIGHT", "캐시가 오래되면 옛 버전으로 빌드됩니다.", "캐시 묵으면 옛 버전이에요."
)


def _assemble(
    source: NewProposition, shortlist: list[str], rules: RuleSet | None = None
) -> AssembledCall:
    call = assemble(rules or default_rule_set(), source, shortlist, _PROPOSITIONS, ())
    assert call is not None
    return call


def test_every_configurable_post_rule_has_an_implementation() -> None:
    assert set(POST_RULES) == set(POST_RULE_NAMES)


def test_unknown_kind_in_yml_is_rejected(tmp_path: Path) -> None:
    broken = RULES_PATH.read_text(encoding="utf-8").replace(
        "targets: [DECISION]", "targets: [MEMO]"
    )
    path = tmp_path / "rules.yml"
    path.write_text(broken, encoding="utf-8")
    with pytest.raises(ValueError, match="MEMO"):
        load_rule_set(path)


def test_action_item_is_only_asked_relations_it_can_start() -> None:
    call = _assemble(_ACTION, list(_PROPOSITIONS))
    assert list(call.schema["schema"]["properties"]) == ["addresses", "implements"]


def test_candidates_are_grouped_by_target_kind() -> None:
    call = _assemble(_ACTION, list(_PROPOSITIONS))
    assert call.candidates == {"addresses": ("issue",), "implements": ("decision",)}


def test_schema_does_not_depend_on_the_shortlist() -> None:
    rules = default_rule_set()
    small = _assemble(_ACTION, ["decision"])
    full = _assemble(_ACTION, list(_PROPOSITIONS))
    assert rules.omit_empty_questions is False
    assert small.schema == full.schema


def test_number_outside_the_question_candidates_is_rejected() -> None:
    call = _assemble(_ACTION, list(_PROPOSITIONS))
    raw = json.dumps({"addresses": ["2"], "implements": []})
    _, rejected = postprocess(default_rule_set(), call, raw, _KINDS)
    assert [item.reason for item in rejected] == ["UNKNOWN_CANDIDATE"]


def test_old_priority_rule_keeps_the_higher_priority_relation() -> None:
    rules = replace(default_rule_set(), post_rules=("one_relation_per_pair",))
    call = _assemble(_INSIGHT, ["decision"], rules)
    raw = json.dumps({"supports": ["1"], "challenges": ["1"], "explains": [], "addresses": []})
    links, _ = postprocess(rules, call, raw, _KINDS)
    assert [link.relation for link in links] == ["CHALLENGES"]


def test_removing_a_rule_from_config_turns_it_off() -> None:
    rules = replace(default_rule_set(), post_rules=())
    call = _assemble(_INSIGHT, ["decision"], rules)
    raw = json.dumps({"supports": ["1"], "challenges": ["1"], "explains": [], "addresses": []})
    links, _ = postprocess(rules, call, raw, _KINDS)
    assert len(links) == 2


def test_no_call_when_every_question_has_no_candidate() -> None:
    assert assemble(default_rule_set(), _ACTION, ["insight"], _PROPOSITIONS, ()) is None


def test_question_kind_without_outgoing_relations_is_never_called() -> None:
    question = NewProposition("new", "QUESTION", "무엇이 원인입니까?", "원인이 뭐죠?")
    assert assemble(default_rule_set(), question, list(_PROPOSITIONS), _PROPOSITIONS, ()) is None


def test_omitting_empty_questions_drops_them_from_the_schema() -> None:
    call = _assemble(_ACTION, ["decision"], replace(default_rule_set(), omit_empty_questions=True))
    assert list(call.schema["schema"]["properties"]) == ["implements"]


def _insight_call() -> AssembledCall:
    return _assemble(_INSIGHT, ["decision", "issue"])


def _issue_answers(explains: list[str], addresses: list[str]) -> str:
    return json.dumps(
        {"supports": [], "challenges": [], "explains": explains, "addresses": addresses}
    )


def test_prefer_policy_keeps_explanation_over_response_on_an_issue() -> None:
    links, _ = postprocess(
        default_rule_set(), _insight_call(), _issue_answers(["1"], ["1"]), _KINDS
    )
    assert [link.relation for link in links] == ["EXPLAINS"]


def test_support_and_challenge_on_one_pair_are_held_for_review() -> None:
    raw = json.dumps({"supports": ["1"], "challenges": ["1"], "explains": [], "addresses": []})
    _, rejected = postprocess(default_rule_set(), _insight_call(), raw, _KINDS)
    assert [item.reason for item in rejected] == ["PAIR_REVIEW", "PAIR_REVIEW"]
