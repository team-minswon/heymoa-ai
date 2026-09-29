"""APP-600 ②-c-1 관계 호출 원시 출력을 쌍 정책과 옛 우선순위 규칙으로 재생해 비교합니다. LLM을 부르지 않습니다."""

import argparse
import json
from collections import Counter
from dataclasses import replace
from pathlib import Path
from typing import Any

from benchmarks.retrieval.relation import RelationQuery, load_relation_set
from benchmarks.retrieval.relation_assembly import NewProposition, assemble, postprocess
from benchmarks.retrieval.relation_rules import RuleSet, default_rule_set

ROOT = Path(__file__).parents[1]
DATA = ROOT / "benchmarks/retrieval/resources/relation-retrieval-synthetic.json"
_BASE = ("endpoint_kinds", "irreflexive")
ARMS = {"priority": (*_BASE, "one_relation_per_pair"), "pair_policy": (*_BASE, "pair_policy")}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--compare", type=Path, required=True, help="run_app600_relation_judge 결과"
    )
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = replay(json.loads(args.compare.read_text(encoding="utf-8")))
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(result["summary"], ensure_ascii=False, indent=1))


def replay(compare: dict[str, Any]) -> dict[str, Any]:
    notes = load_relation_set(DATA)
    propositions = {item.id: item for note in notes for item in note.propositions}
    kinds = {key: item.kind for key, item in propositions.items()}
    queries = {query.id: query for note in notes for query in note.queries}
    edges = {note.note_id: note.edges for note in notes}
    drafts = {row["query"]: row["content"] for row in compare["model_drafts"]}
    rows = []
    for row in compare["rows"]:
        if row["method"] != "assembled" or row["raw"] is None:
            continue
        query = queries[row["query"]]
        draft = query.content if row["arm"] == "gold" else drafts[query.id]
        for arm, post_rules in ARMS.items():
            rules = replace(default_rule_set(), post_rules=post_rules)
            rows.append(
                {"arm": arm, "draft": row["arm"], "query": query.id}
                | _grade(rules, query, draft, row, propositions, edges, kinds)
            )
    return {"rows": rows, "summary": _summary(rows)}


def _grade(
    rules: RuleSet,
    query: RelationQuery,
    draft: str,
    row: dict[str, Any],
    propositions: dict[str, Any],
    edges: dict[str, Any],
    kinds: dict[str, str],
) -> dict[str, Any]:
    source = NewProposition(query.id, query.kind, draft, query.utterance)
    call = assemble(rules, source, row["slots"], propositions, edges[query.note_id])
    if call is None:
        raise ValueError(f"{query.id}는 원시 출력이 있는데 조립이 생략됩니다")
    links, rejected = postprocess(rules, call, row["raw"], kinds)
    return {
        "hit_strict": any(
            link.target in query.targets and link.relation == query.relation for link in links
        ),
        "gold_held": any(
            r.link is not None
            and r.link.target in query.targets
            and r.link.relation == query.relation
            for r in rejected
        ),
        "links": len(links),
        "reasons": [item.reason for item in rejected],
    }


def _summary(rows: list[dict[str, Any]]) -> dict[str, Any]:
    output: dict[str, Any] = {}
    for key in sorted({(row["arm"], row["draft"]) for row in rows}):
        group = [row for row in rows if (row["arm"], row["draft"]) == key]
        output["·".join(key)] = {
            "calls": len(group),
            "recall_strict": sum(row["hit_strict"] for row in group) / len(group),
            "gold_removed_or_held": sum(row["gold_held"] for row in group),
            "links_per_call": sum(row["links"] for row in group) / len(group),
            "reasons": dict(Counter(reason for row in group for reason in row["reasons"])),
        }
    return output


if __name__ == "__main__":
    main()
