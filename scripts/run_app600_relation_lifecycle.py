"""APP-600 ②-c-4 간선 생애주기 시뮬레이터를 합성 corpus에 돌립니다. LLM을 부르지 않습니다."""

import argparse
import json
from pathlib import Path

from benchmarks.relation.scenarios import run_scenarios
from benchmarks.retrieval.relation import load_relation_set
from heymoa.infrastructure.policies.loading import load_policies

ROOT = Path(__file__).parents[1]
DATA = ROOT / "benchmarks/retrieval/resources/relation-retrieval-synthetic.json"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    policy = load_policies().relations
    notes = load_relation_set(DATA)
    challenge = policy.model_copy(update={"supersession_kinds": frozenset({"CHALLENGES"})})
    result = {
        "challenge_supersedes": run_scenarios(challenge, notes),
        "no_supersession_trigger": run_scenarios(
            policy.model_copy(update={"supersession_kinds": frozenset()}), notes
        ),
    }
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    summary = {
        arm: {
            "below_full_accuracy": {
                name: row["correct"] for name, row in body["accuracy"].items() if row["correct"] < 1
            },
            "invariant_violations": body["invariants"]["violations"],
        }
        for arm, body in result.items()
    }
    print(json.dumps(summary, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
