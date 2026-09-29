"""APP-600 ② 관계 호출 R을 기준선(관계 여섯 한 프롬프트)과 조립기 두 팔로, 정답·모델 초안 입력에서 잽니다."""

import argparse
import asyncio
import json
import statistics
import time
from dataclasses import replace
from pathlib import Path
from typing import Any

import httpx
from dotenv import dotenv_values

from benchmarks.retrieval.corpus import CandidateDocument, RetrievalCase
from benchmarks.retrieval.korean import KoreanLexicalAnalyzer
from benchmarks.retrieval.rankers import lexical_rankings
from benchmarks.retrieval.relation import RelationNote, RelationQuery, load_relation_set
from benchmarks.retrieval.relation_assembly import NewProposition, assemble, postprocess
from benchmarks.retrieval.relation_judge import (
    build_shortlist,
    grade_links,
    output_schema,
    render_input,
    system_prompt,
)
from benchmarks.retrieval.relation_rules import RuleSet, default_rule_set
from benchmarks.retrieval.vector import MODEL_ARMS, embed_and_rank

ROOT = Path(__file__).parents[1]
DATA = ROOT / "benchmarks/retrieval/resources/relation-retrieval-synthetic.json"
DICTIONARY = ROOT / "benchmarks/retrieval/resources/heymoa-dictionary.txt"
MODEL = "openai/gpt-5.6-luna"
EXHAUSTIVE_CANDIDATES = 30
CONCURRENCY = 6
REPEATS = 2
METHODS = ("baseline", "assembled", "assembled_omit", "assembled_all")
_DRAFT_SCHEMA = {
    "name": "draft",
    "strict": True,
    "schema": {
        "type": "object",
        "properties": {"content": {"type": "string"}},
        "required": ["content"],
        "additionalProperties": False,
    },
}
_DRAFT_PROMPT = (
    "회의 발화 하나를 회의록에 남길 명제 한 문장으로 씁니다. 주어는 화자가 아니라 논의 대상입니다. "
    "지시어는 주어진 주제 안에서 풀되, 발화에 없는 사실을 더하지 않습니다."
)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument(
        "--model", default=MODEL, help="관계 판정 모델. 초안은 늘 기본 모델이 씁니다"
    )
    parser.add_argument("--methods", default="baseline,assembled,assembled_omit")
    parser.add_argument("--drafts-from", type=Path, help="이전 결과의 모델 초안을 그대로 씁니다")
    args = parser.parse_args()
    methods = tuple(args.methods.split(","))
    if unknown := set(methods) - set(METHODS):
        raise SystemExit(f"모르는 method: {sorted(unknown)}")
    previous = (
        json.loads(args.drafts_from.read_text(encoding="utf-8")) if args.drafts_from else None
    )
    output = args.output
    result = asyncio.run(_run(args.model, methods, previous))
    output.write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(result["summary"], ensure_ascii=False, indent=1))


async def _run(
    model: str, methods: tuple[str, ...], previous: dict[str, Any] | None
) -> dict[str, Any]:
    env = dotenv_values(ROOT / ".env")
    notes = load_relation_set(DATA)
    queries = tuple(query for note in notes for query in note.queries)
    headers = {"Authorization": f"Bearer {env['LLM_API_KEY']}"}
    limit = asyncio.Semaphore(CONCURRENCY)
    async with httpx.AsyncClient(
        base_url=str(env["GATEWAY_BASE_URL"]), headers=headers, timeout=60
    ) as client:
        topics = {note.note_id: note for note in notes}
        model_drafts = (
            previous["model_drafts"]
            if previous
            else await asyncio.gather(
                *(_draft(client, limit, query, topics[query.note_id]) for query in queries)
            )
        )
        drafts = {
            "gold": {query.id: query.content for query in queries},
            "model": {
                query.id: row["content"] for query, row in zip(queries, model_drafts, strict=True)
            },
        }
        calls = [
            (method, arm, repeat, query)
            for method in methods
            for arm in drafts
            for repeat in range(REPEATS)
            for query in queries
        ]
        shortlists = {arm: _shortlists(notes, queries, texts, env) for arm, texts in drafts.items()}
        rows = await asyncio.gather(
            *(
                _judge(
                    client,
                    limit,
                    notes,
                    drafts[arm][query.id],
                    query,
                    shortlists[arm][query.id],
                    (method, arm, repeat),
                    model,
                )
                for method, arm, repeat, query in calls
            )
        )
    return {
        "model": model,
        "model_drafts": model_drafts,
        "rows": rows,
        "summary": _summary(rows),
    }


async def _draft(
    client: httpx.AsyncClient, limit: asyncio.Semaphore, query: RelationQuery, note: RelationNote
) -> dict[str, Any]:
    text = f"회의 주제: {note.topic}\n명제 종류: {query.kind}\n발화: {query.utterance}"
    body, _, _ = await _call(client, limit, _DRAFT_PROMPT, text, _DRAFT_SCHEMA, MODEL)
    return {"query": query.id, "content": json.loads(body or "{}").get("content", query.utterance)}


async def _judge(
    client: httpx.AsyncClient,
    limit: asyncio.Semaphore,
    notes: tuple[RelationNote, ...],
    draft: str,
    query: RelationQuery,
    slots: tuple[str, ...],
    label: tuple[str, str, int],
    model: str,
) -> dict[str, Any]:
    method, arm, repeat = label
    propositions = {item.id: item for note in notes for item in note.propositions}
    kinds = {key: item.kind for key, item in propositions.items()}
    row: dict[str, Any] = {
        "method": method,
        "arm": arm,
        "repeat": repeat,
        "query": query.id,
        "relation": query.relation,
        "slots": list(slots),
        "target_in_shortlist": bool(query.targets & set(slots)),
    }
    if method == "baseline":
        rendered = render_input(draft, query, slots, propositions)
        body, usage, elapsed = await _call(
            client, limit, system_prompt(), rendered, output_schema(False), model
        )
        grade = grade_links(body, query, slots, kinds)
        found = _baseline_links(body, slots)
        return (
            row
            | _grade_row(query, found, list(grade.violations), grade.parsed, False)
            | {
                "raw": body,
                "elapsed_ms": elapsed,
                "usage": usage,
            }
        )
    rules = _rules(method)
    source = NewProposition(query.id, query.kind, draft, query.utterance)
    note = next(item for item in notes if item.note_id == query.note_id)
    if method == "assembled_all":
        allowed = rules.targets_of(query.kind)
        rest = [item.id for item in note.propositions if item.kind in allowed]
        slots = tuple(dict.fromkeys((*slots, *rest)))
        row["slots"] = list(slots)
        row["target_in_shortlist"] = bool(query.targets & set(slots))
    call = assemble(rules, source, slots, propositions, note.edges)
    if call is None:
        return (
            row
            | _grade_row(query, [], [], True, True)
            | {
                "raw": None,
                "elapsed_ms": 0.0,
                "usage": {},
            }
        )
    body, usage, elapsed = await _call(client, limit, call.system, call.user, call.schema, model)
    links, rejected = postprocess(rules, call, body, kinds)
    parsed = not any(item.reason == "SCHEMA" for item in rejected)
    found = [(link.target, link.relation) for link in links]
    reasons = [item.reason for item in rejected]
    return (
        row
        | _grade_row(query, found, reasons, parsed, False)
        | {
            "raw": body,
            "elapsed_ms": elapsed,
            "usage": usage,
        }
    )


def _rules(method: str) -> RuleSet:
    rules = replace(default_rule_set(), omit_empty_questions=method == "assembled_omit")
    if method == "assembled_all":
        return replace(rules, max_candidates=EXHAUSTIVE_CANDIDATES)
    return rules


def _grade_row(
    query: RelationQuery,
    found: list[tuple[str, str]],
    violations: list[str],
    parsed: bool,
    skipped: bool,
) -> dict[str, Any]:
    gold = [pair for pair in found if pair[0] in query.targets and pair[1] == query.relation]
    return {
        "parsed": parsed,
        "skipped": skipped,
        "links_found": sorted(found),
        "links": len(found),
        "gold_links": len(gold),
        "other_links": sum(target not in query.targets for target, _ in found),
        "hit_strict": bool(gold),
        "hit_target": any(target in query.targets for target, _ in found),
        "violations": violations,
    }


def _baseline_links(raw: str | None, slots: tuple[str, ...]) -> list[tuple[str, str]]:
    try:
        entries = json.loads(raw or "")["links"]
    except (ValueError, KeyError, TypeError):
        return []
    return [
        (slots[int(link["id"][1:]) - 1], link["kind"])
        for entry in entries
        for link in entry["to"]
        if int(link["id"][1:]) <= len(slots)
    ]


async def _call(
    client: httpx.AsyncClient,
    limit: asyncio.Semaphore,
    system: str,
    user: str,
    schema: dict[str, Any],
    model: str,
) -> tuple[str | None, dict[str, Any], float]:
    payload = {
        "model": model,
        "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
        "response_format": {"type": "json_schema", "json_schema": schema},
        "reasoning": {"effort": "none"},
        "max_tokens": 1024,
    }
    async with limit:
        started = time.perf_counter()
        try:
            response = await client.post("/chat/completions", json=payload)
            response.raise_for_status()
            body = response.json()
        except (httpx.HTTPError, ValueError) as error:
            return None, {"error": type(error).__name__}, (time.perf_counter() - started) * 1000
    elapsed = (time.perf_counter() - started) * 1000
    return body["choices"][0]["message"]["content"], body.get("usage", {}), elapsed


def _shortlists(
    notes: tuple[RelationNote, ...],
    queries: tuple[RelationQuery, ...],
    texts: dict[str, str],
    env: dict[str, str | None],
) -> dict[str, tuple[str, ...]]:
    documents = tuple(
        CandidateDocument(item.id, item.content, note.note_id)
        for note in notes
        for item in note.propositions
    )
    analyzer = KoreanLexicalAnalyzer(DICTIONARY)
    kiwi_documents = tuple(
        CandidateDocument(item.candidate_id, row.lexical_text, item.source)
        for item, row in zip(
            documents, analyzer.analyze_batch(tuple(d.text for d in documents)), strict=True
        )
    )
    kiwi_queries = analyzer.analyze_batch(tuple(texts[query.id] for query in queries))
    arm = next(item for item in MODEL_ARMS if item.name == "multilingual-e5-large")
    cases = tuple(
        RetrievalCase(query.id, texts[query.id], "", "synthetic", "") for query in queries
    )
    with httpx.Client(
        base_url="https://openrouter.ai",
        headers={"Authorization": f"Bearer {env['OPENROUTER_API_KEY']}"},
        timeout=120,
    ) as client:
        dense = embed_and_rank(client, arm, cases, documents).rankings
    kinds = {item.id: item.kind for note in notes for item in note.propositions}
    members = {note.note_id: frozenset(item.id for item in note.propositions) for note in notes}
    edges = {note.note_id: note.edges for note in notes}
    return {
        query.id: build_shortlist(
            query,
            (lexical_rankings(kiwi.lexical_text, kiwi_documents)["trgm-reference"], vector),
            kinds,
            members[query.note_id],
            edges[query.note_id],
        )
        for query, kiwi, vector in zip(queries, kiwi_queries, dense, strict=True)
    }


def _summary(rows: list[dict[str, Any]]) -> dict[str, Any]:
    groups: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        groups.setdefault(f"{row['method']}·{row['arm']}", []).append(row)
    return {name: _arm_summary(items) for name, items in groups.items()}


def _arm_summary(rows: list[dict[str, Any]]) -> dict[str, Any]:
    reachable = [row for row in rows if row["target_in_shortlist"]]
    links = sum(row["links"] for row in rows)
    called = [row for row in rows if not row["skipped"]]
    latencies = sorted(row["elapsed_ms"] for row in called)
    return {
        "calls": len(rows),
        "skipped_calls": len(rows) - len(called),
        "parsed": sum(row["parsed"] for row in rows) / len(rows),
        "target_in_shortlist": len(reachable) / len(rows),
        "recall_strict": sum(row["hit_strict"] for row in rows) / len(rows),
        "recall_strict_when_reachable": sum(row["hit_strict"] for row in reachable)
        / len(reachable),
        "recall_target_any_kind": sum(row["hit_target"] for row in rows) / len(rows),
        "links_per_call": links / len(rows),
        "gold_share_of_links": sum(row["gold_links"] for row in rows) / links if links else 0.0,
        "empty_calls": sum(row["links"] == 0 for row in rows) / len(rows),
        "violations": sum(len(row["violations"]) for row in rows),
        "latency_p50_ms": statistics.median(latencies),
        "latency_p95_ms": latencies[int(len(latencies) * 0.95) - 1],
        "output_tokens_mean": statistics.mean(
            row["usage"].get("completion_tokens", 0) for row in called
        ),
        "input_tokens_mean": statistics.mean(
            row["usage"].get("prompt_tokens", 0) for row in called
        ),
        "cached_share": sum(
            row["usage"].get("prompt_tokens_details", {}).get("cached_tokens", 0) for row in rows
        )
        / max(1, sum(row["usage"].get("prompt_tokens", 0) for row in rows)),
        "cost_usd": sum(row["usage"].get("cost", 0.0) for row in rows),
        "repeat_agreement": _agreement(rows),
    }


def _agreement(rows: list[dict[str, Any]]) -> float:
    by_query: dict[str, list[str]] = {}
    for row in rows:
        by_query.setdefault(row["query"], []).append(_link_set(row))
    pairs = [values for values in by_query.values() if len(values) == REPEATS]
    return sum(len(set(values)) == 1 for values in pairs) / len(pairs) if pairs else 0.0


def _link_set(row: dict[str, Any]) -> str:
    return json.dumps(row["links_found"]) if row["parsed"] else "UNPARSED"


if __name__ == "__main__":
    main()
