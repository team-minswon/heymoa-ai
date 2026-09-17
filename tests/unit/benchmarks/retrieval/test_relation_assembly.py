import json
from dataclasses import replace
from pathlib import Path

import pytest

from benchmarks.retrieval.relation import Proposition
from benchmarks.retrieval.relation_assembly import (
    POST_RULES,
    NewProposition,
    assemble,
    postprocess,
)
from benchmarks.retrieval.relation_rules import (
    POST_RULE_NAMES,
    RULES_PATH,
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
    call = assemble(default_rule_set(), _ACTION, list(_PROPOSITIONS), _PROPOSITIONS, ())
    assert list(call.schema["schema"]["properties"]) == ["addresses", "implements"]


def test_candidates_are_grouped_by_target_kind() -> None:
    call = assemble(default_rule_set(), _ACTION, list(_PROPOSITIONS), _PROPOSITIONS, ())
    assert call.candidates == {"addresses": ("issue",), "implements": ("decision",)}


def test_schema_does_not_depend_on_the_shortlist() -> None:
    rules = default_rule_set()
    small = assemble(rules, _ACTION, ["decision"], _PROPOSITIONS, ())
    full = assemble(rules, _ACTION, list(_PROPOSITIONS), _PROPOSITIONS, ())
    assert small.schema == full.schema


def test_number_outside_the_question_candidates_is_rejected() -> None:
    call = assemble(default_rule_set(), _ACTION, list(_PROPOSITIONS), _PROPOSITIONS, ())
    raw = json.dumps({"addresses": ["2"], "implements": []})
    _, rejected = postprocess(default_rule_set(), call, raw, _KINDS)
    assert [item.reason for item in rejected] == ["UNKNOWN_CANDIDATE"]


def test_same_pair_keeps_the_higher_priority_relation() -> None:
    call = assemble(default_rule_set(), _INSIGHT, ["decision"], _PROPOSITIONS, ())
    raw = json.dumps({"supports": ["1"], "challenges": ["1"], "explains": [], "addresses": []})
    links, _ = postprocess(default_rule_set(), call, raw, _KINDS)
    assert [link.relation for link in links] == ["CHALLENGES"]


def test_removing_a_rule_from_config_turns_it_off() -> None:
    rules = replace(default_rule_set(), post_rules=())
    call = assemble(rules, _INSIGHT, ["decision"], _PROPOSITIONS, ())
    raw = json.dumps({"supports": ["1"], "challenges": ["1"], "explains": [], "addresses": []})
    links, _ = postprocess(rules, call, raw, _KINDS)
    assert len(links) == 2
