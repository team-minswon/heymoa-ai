"""APP-600 ② 관계 호출 R을 합성 corpus에서 정답 초안·모델 초안 두 입력으로 잽니다."""

import argparse
import asyncio
import json
import statistics
import time
from dataclasses import asdict
from pathlib import Path
from typing import Any

import httpx
from dotenv import dotenv_values

from benchmarks.retrieval.corpus import CandidateDocument, RetrievalCase
from benchmarks.retrieval.korean import KoreanLexicalAnalyzer
from benchmarks.retrieval.rankers import lexical_rankings
from benchmarks.retrieval.relation import RelationNote, RelationQuery, load_relation_set
from benchmarks.retrieval.relation_judge import (
    build_shortlist,
    grade_links,
    output_schema,
    render_input,
    system_prompt,
)
from benchmarks.retrieval.vector import MODEL_ARMS, embed_and_rank

ROOT = Path(__file__).parents[1]
DATA = ROOT / "benchmarks/retrieval/resources/relation-retrieval-synthetic.json"
DICTIONARY = ROOT / "benchmarks/retrieval/resources/heymoa-dictionary.txt"
MODEL = "openai/gpt-5.6-luna"
CONCURRENCY = 6
REPEATS = 2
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
    output = parser.parse_args().output
    result = asyncio.run(_run())
    output.write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(result["summary"], ensure_ascii=False, indent=1))


async def _run() -> dict[str, Any]:
    env = dotenv_values(ROOT / ".env")
    notes = load_relation_set(DATA)
    queries = tuple(query for note in notes for query in note.queries)
    headers = {"Authorization": f"Bearer {env['LLM_API_KEY']}"}
    limit = asyncio.Semaphore(CONCURRENCY)
    async with httpx.AsyncClient(
        base_url=str(env["GATEWAY_BASE_URL"]), headers=headers, timeout=60
    ) as client:
        topics = {note.note_id: note for note in notes}
        model_drafts = await asyncio.gather(
            *(_draft(client, limit, query, topics[query.note_id]) for query in queries)
        )
        drafts = {
            "gold": {query.id: query.content for query in queries},
            "model": {
                query.id: row["content"] for query, row in zip(queries, model_drafts, strict=True)
            },
        }
        calls = [
            (arm, analysis, repeat, query)
            for arm in drafts
            for analysis in (False, True)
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
                    arm,
                    analysis,
                    repeat,
                )
                for arm, analysis, repeat, query in calls
            )
        )
    return {"model_drafts": model_drafts, "rows": rows, "summary": _summary(rows)}


async def _draft(
    client: httpx.AsyncClient, limit: asyncio.Semaphore, query: RelationQuery, note: RelationNote
) -> dict[str, Any]:
    text = f"회의 주제: {note.note_id}\n명제 종류: {query.kind}\n발화: {query.utterance}"
    body, _, _ = await _call(client, limit, _DRAFT_PROMPT, text, _DRAFT_SCHEMA)
    return {"query": query.id, "content": json.loads(body or "{}").get("content", query.utterance)}


async def _judge(
    client: httpx.AsyncClient,
    limit: asyncio.Semaphore,
    notes: tuple[RelationNote, ...],
    draft: str,
    query: RelationQuery,
    slots: tuple[str, ...],
    arm: str,
    analysis: bool,
    repeat: int,
) -> dict[str, Any]:
    propositions = {item.id: item for note in notes for item in note.propositions}
    kinds = {key: item.kind for key, item in propositions.items()}
    rendered = render_input(draft, query, slots, propositions)
    body, usage, elapsed = await _call(
        client, limit, system_prompt(), rendered, output_schema(analysis)
    )
    grade = grade_links(body, query, slots, kinds)
    return {
        "arm": arm,
        "analysis": analysis,
        "repeat": repeat,
        "query": query.id,
        "relation": query.relation,
        "slots": list(slots),
        "raw": body,
        "elapsed_ms": elapsed,
        "usage": usage,
    } | asdict(grade)


async def _call(
    client: httpx.AsyncClient,
    limit: asyncio.Semaphore,
    system: str,
    user: str,
    schema: dict[str, Any],
) -> tuple[str | None, dict[str, Any], float]:
    payload = {
        "model": MODEL,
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
        groups.setdefault(f"{row['arm']}·analysis={row['analysis']}", []).append(row)
    return {name: _arm_summary(items) for name, items in groups.items()}


def _arm_summary(rows: list[dict[str, Any]]) -> dict[str, Any]:
    reachable = [row for row in rows if row["target_in_shortlist"]]
    links = sum(row["links"] for row in rows)
    latencies = sorted(row["elapsed_ms"] for row in rows)
    return {
        "calls": len(rows),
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
            row["usage"].get("completion_tokens", 0) for row in rows
        ),
        "input_tokens_mean": statistics.mean(row["usage"].get("prompt_tokens", 0) for row in rows),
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
    try:
        links = json.loads(row["raw"])["links"]
    except (TypeError, ValueError, KeyError):
        return "UNPARSED"
    slots = row["slots"]
    return json.dumps(
        sorted(
            (slots[int(link["id"][1:]) - 1], link["kind"])
            for entry in links
            for link in entry["to"]
            if int(link["id"][1:]) <= len(slots)
        )
    )


if __name__ == "__main__":
    main()
