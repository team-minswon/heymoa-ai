"""APP-600 ① 축 B 관계 대상 검색을 합성 corpus에서 격자로 잽니다."""

import argparse
import json
import os
from pathlib import Path
from typing import Any

import httpx
from dotenv import dotenv_values

from benchmarks.retrieval.corpus import CandidateDocument, RetrievalCase
from benchmarks.retrieval.korean import KoreanLexicalAnalyzer
from benchmarks.retrieval.rankers import lexical_rankings
from benchmarks.retrieval.relation import RelationQuery, load_relation_set
from benchmarks.retrieval.relation_grid import evaluate_grid, grid_configs
from benchmarks.retrieval.vector import MODEL_ARMS, embed_and_rank

ROOT = Path(__file__).parents[1]
DATA = ROOT / "benchmarks/retrieval/resources/relation-retrieval-synthetic.json"
DICTIONARY = ROOT / "benchmarks/retrieval/resources/heymoa-dictionary.txt"
DENSE = ("multilingual-e5-large", "openai-small")
VARIANTS = ("utterance", "content")

type Rankings = dict[tuple[str, str], dict[str, tuple[str, ...]]]


def main() -> None:
    args = _arguments()
    notes = load_relation_set(DATA)
    documents = tuple(
        CandidateDocument(item.id, item.content, note.note_id)
        for note in notes
        for item in note.propositions
    )
    queries = tuple(query for note in notes for query in note.queries)
    kinds = {item.id: item.kind for note in notes for item in note.propositions}
    lanes = _lexical(queries, documents)
    receipts = _dense(queries, documents, lanes) if not args.no_provider else {}
    dense = tuple(name for name in DENSE if (name, "content") in lanes)
    rows = evaluate_grid(
        grid_configs(dense, ("kiwi-trgm", "kiwi-bm25", "raw-trgm")),
        queries,
        lanes,
        kinds,
        {item.candidate_id: item.source for item in documents},
        {note.note_id: note.edges for note in notes},
    )
    args.output.write_text(
        json.dumps(
            {"contract": _contract(notes, queries, receipts), "rows": rows}, ensure_ascii=False
        ),
        encoding="utf-8",
    )
    print(f"{len(rows)} 조합, 결과 {args.output}")


def _arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--no-provider", action="store_true", help="dense lane을 뺍니다.")
    return parser.parse_args()


def _lexical(
    queries: tuple[RelationQuery, ...], documents: tuple[CandidateDocument, ...]
) -> Rankings:
    analyzer = KoreanLexicalAnalyzer(DICTIONARY)
    analyzed = analyzer.analyze_batch(tuple(item.text for item in documents))
    kiwi_documents = tuple(
        CandidateDocument(item.candidate_id, row.lexical_text, item.source)
        for item, row in zip(documents, analyzed, strict=True)
    )
    lanes: Rankings = {}
    for variant in VARIANTS:
        texts = tuple(_query_text(query, variant) for query in queries)
        kiwi_texts = analyzer.analyze_batch(texts)
        for query, text, kiwi in zip(queries, texts, kiwi_texts, strict=True):
            raw = lexical_rankings(text, documents)
            analyzed_rankings = lexical_rankings(kiwi.lexical_text, kiwi_documents)
            lanes.setdefault(("raw-trgm", variant), {})[query.id] = raw["trgm-reference"]
            lanes.setdefault(("kiwi-trgm", variant), {})[query.id] = analyzed_rankings[
                "trgm-reference"
            ]
            lanes.setdefault(("kiwi-bm25", variant), {})[query.id] = analyzed_rankings[
                "bm25-reference"
            ]
    return lanes


def _dense(
    queries: tuple[RelationQuery, ...],
    documents: tuple[CandidateDocument, ...],
    lanes: Rankings,
) -> dict[str, Any]:
    key = os.environ.get("OPENROUTER_API_KEY") or str(
        dotenv_values(ROOT / ".env").get("OPENROUTER_API_KEY", "")
    )
    if not key:
        raise ValueError("OPENROUTER_API_KEY가 없습니다")
    receipts: dict[str, Any] = {}
    headers = {"Authorization": f"Bearer {key}"}
    with httpx.Client(base_url="https://openrouter.ai", headers=headers, timeout=120) as client:
        for arm in (item for item in MODEL_ARMS if item.name in DENSE):
            for variant in VARIANTS:
                cases = tuple(
                    RetrievalCase(query.id, _query_text(query, variant), "", "synthetic", "")
                    for query in queries
                )
                result = embed_and_rank(client, arm, cases, documents)
                lanes[arm.name, variant] = {
                    query.id: ranking
                    for query, ranking in zip(queries, result.rankings, strict=True)
                }
                receipts[f"{arm.name}:{variant}"] = {
                    "model": arm.model,
                    "dimensions": result.dimensions,
                    "input_tokens": result.input_tokens,
                    "estimated_cost_usd": result.input_tokens * arm.price_per_input_token_usd,
                    "input_sha256": result.input_sha256,
                }
    return receipts


def _query_text(query: RelationQuery, variant: str) -> str:
    return query.utterance if variant == "utterance" else query.content


def _contract(notes: Any, queries: tuple[RelationQuery, ...], receipts: Any) -> dict[str, Any]:
    return {
        "issue": "APP-600",
        "step": "① 축 B 관계 대상 검색",
        "data": DATA.name,
        "use": "배선·흐름 확인용. 채택 판정 근거가 아닙니다",
        "notes": len(notes),
        "queries": len(queries),
        "propositions": sum(len(note.propositions) for note in notes),
        "raw_text_sent": "합성 corpus만 embedding provider로 보냅니다",
        "embeddings": receipts,
    }


if __name__ == "__main__":
    main()
