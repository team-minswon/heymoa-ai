import pytest
from scripts.run_app600_relation_lifecycle import DATA

from benchmarks.relation.scenarios import run_scenarios
from benchmarks.retrieval.relation import load_relation_set
from heymoa.infrastructure.policies.loading import load_policies

pytestmark = pytest.mark.benchmark


def test_운영_정책의_생애주기가_결정표와_불변식을_지킵니다() -> None:
    result = run_scenarios(load_policies().relations, load_relation_set(DATA), seed=7)
    wrong = {
        name: row["correct"]
        for name, row in result["accuracy"].items()
        if row["correct"] < 1 and name != "D2:supersession_flag"
    }
    assert (wrong, sum(result["invariants"]["violations"].values())) == ({}, 0)
