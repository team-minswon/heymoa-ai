"""APP-600 lexical lane을 ephemeral PostgreSQL에서 확인합니다."""

import argparse
import json
import time
from dataclasses import asdict
from pathlib import Path
from typing import Any

import psycopg

from benchmarks.grading.retrieval import RetrievalObservation, measure_retrieval
from benchmarks.retrieval.corpus import CandidateDocument, RetrievalCase, load_app600_pilot
from benchmarks.retrieval.korean import KoreanLexicalAnalyzer

ROOT = Path(__file__).parents[1]
DICTIONARY = ROOT / "benchmarks/retrieval/resources/heymoa-dictionary.txt"
DEFAULT_TC39 = Path("/home/min/Projects/HeyMoa/datasets-store/tc39-notes")
POOL_SIZES = (100, 300, 500)


def main() -> None:
    arguments = _arguments()
    cases, documents = load_app600_pilot(ROOT, arguments.tc39)
    with psycopg.connect(arguments.database_url) as connection:
        metadata = _prepare(connection, documents, pg_bigm=arguments.pg_bigm)
        metadata["representative_plan_nodes"] = _plans(
            connection, cases[0], pg_bigm=arguments.pg_bigm
        )
        lanes = _run_lanes(connection, cases, pg_bigm=arguments.pg_bigm)
    output = {
        "contract": {
            "issue": "APP-600",
            "holdout_accessed": False,
            "ephemeral_database": True,
            **metadata,
        },
        "lanes": lanes,
    }
    arguments.output.write_text(
        json.dumps(output, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(json.dumps(_summary(lanes), ensure_ascii=False, indent=2))


def _arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--database-url", required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--tc39", type=Path, default=DEFAULT_TC39)
    parser.add_argument("--pg-bigm", action="store_true")
    return parser.parse_args()


def _prepare(
    connection: psycopg.Connection[Any],
    documents: tuple[CandidateDocument, ...],
    *,
    pg_bigm: bool,
) -> dict[str, Any]:
    analyzer = KoreanLexicalAnalyzer(DICTIONARY)
    lexical = analyzer.analyze_batch(tuple(item.text for item in documents))
    with connection.cursor() as cursor:
        cursor.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm")
        if pg_bigm:
            cursor.execute("CREATE EXTENSION IF NOT EXISTS pg_bigm")
        cursor.execute(
            "CREATE TEMP TABLE retrieval(candidate_id text, ordinal int, content text, lexical_text text)"
        )
        cursor.executemany(
            "INSERT INTO retrieval VALUES (%s, %s, %s, %s)",
            (
                (item.candidate_id, ordinal, item.text, analysis.lexical_text)
                for ordinal, (item, analysis) in enumerate(
                    zip(documents, lexical, strict=True), start=1
                )
            ),
        )
        cursor.execute(
            "CREATE INDEX retrieval_raw_trgm ON retrieval USING gist(content gist_trgm_ops)"
        )
        cursor.execute(
            "CREATE INDEX retrieval_lex_trgm ON retrieval USING gist(lexical_text gist_trgm_ops)"
        )
        cursor.execute(
            "CREATE INDEX retrieval_raw_fts ON retrieval USING gin(to_tsvector('simple', content))"
        )
        cursor.execute(
            "CREATE INDEX retrieval_lex_fts ON retrieval USING gin(to_tsvector('simple', lexical_text))"
        )
        if pg_bigm:
            cursor.execute(
                "CREATE INDEX retrieval_raw_bigm ON retrieval USING gin(content gin_bigm_ops)"
            )
            cursor.execute(
                "CREATE INDEX retrieval_lex_bigm ON retrieval USING gin(lexical_text gin_bigm_ops)"
            )
        cursor.execute("SELECT extversion FROM pg_extension WHERE extname = 'pg_trgm'")
        extension_version = _first(cursor)
        bigm_version = None
        if pg_bigm:
            cursor.execute("SELECT extversion FROM pg_extension WHERE extname = 'pg_bigm'")
            bigm_version = _first(cursor)
        cursor.execute("SHOW server_version")
        postgres_version = _first(cursor)
    return {
        "postgres_version": postgres_version,
        "pg_trgm_version": extension_version,
        "pg_bigm_version": bigm_version,
        "analyzer_version": lexical[0].analyzer_version,
        "raw_text_persisted_in_output": False,
    }


def _first(cursor: psycopg.Cursor[Any]) -> Any:
    row = cursor.fetchone()
    if row is None:
        raise ValueError("PostgreSQL metadata query가 빈 결과를 반환했습니다")
    return row[0]


def _run_lanes(
    connection: psycopg.Connection[Any],
    cases: tuple[RetrievalCase, ...],
    *,
    pg_bigm: bool,
) -> dict[str, Any]:
    analyzer = KoreanLexicalAnalyzer(DICTIONARY)
    lexical_queries = analyzer.analyze_batch(tuple(item.query for item in cases))
    output: dict[str, Any] = {}
    for size in POOL_SIZES:
        definitions = {
            "postgres-trgm-raw": ("trgm", tuple(item.query for item in cases), "content"),
            "postgres-trgm-kiwi": (
                "trgm",
                tuple(item.lexical_text for item in lexical_queries),
                "lexical_text",
            ),
            "postgres-fts-simple-raw": ("fts", tuple(item.query for item in cases), "content"),
            "postgres-fts-simple-kiwi": (
                "fts",
                tuple(item.lexical_text for item in lexical_queries),
                "lexical_text",
            ),
        }
        if pg_bigm:
            definitions["postgres-bigm-raw"] = (
                "bigm",
                tuple(item.query for item in cases),
                "content",
            )
            definitions["postgres-bigm-kiwi"] = (
                "bigm",
                tuple(item.lexical_text for item in lexical_queries),
                "lexical_text",
            )
        for name, (kind, queries, column) in definitions.items():
            started = time.perf_counter()
            rankings = tuple(_ranking(connection, kind, column, query, size) for query in queries)
            output[f"{name}@{size}"] = _quality(cases, rankings, size) | {
                "elapsed_ms": (time.perf_counter() - started) * 1000,
                "query_count": len(cases),
            }
    return output


def _ranking(
    connection: psycopg.Connection[Any], kind: str, column: str, query: str, size: int
) -> tuple[str, ...]:
    if (kind, column) == ("trgm", "content"):
        statement = "SELECT candidate_id FROM retrieval WHERE ordinal <= %s ORDER BY content <-> %s, candidate_id LIMIT %s"
    elif (kind, column) == ("trgm", "lexical_text"):
        statement = "SELECT candidate_id FROM retrieval WHERE ordinal <= %s ORDER BY lexical_text <-> %s, candidate_id LIMIT %s"
    elif (kind, column) == ("fts", "content"):
        statement = "SELECT candidate_id FROM retrieval WHERE ordinal <= %s AND to_tsvector('simple', content) @@ plainto_tsquery('simple', %s) ORDER BY ts_rank_cd(to_tsvector('simple', content), plainto_tsquery('simple', %s)) DESC, candidate_id LIMIT %s"
    elif (kind, column) == ("fts", "lexical_text"):
        statement = "SELECT candidate_id FROM retrieval WHERE ordinal <= %s AND to_tsvector('simple', lexical_text) @@ plainto_tsquery('simple', %s) ORDER BY ts_rank_cd(to_tsvector('simple', lexical_text), plainto_tsquery('simple', %s)) DESC, candidate_id LIMIT %s"
    elif (kind, column) == ("bigm", "content"):
        statement = "SELECT candidate_id FROM retrieval WHERE ordinal <= %s ORDER BY bigm_similarity(content, %s) DESC, candidate_id LIMIT %s"
    elif (kind, column) == ("bigm", "lexical_text"):
        statement = "SELECT candidate_id FROM retrieval WHERE ordinal <= %s ORDER BY bigm_similarity(lexical_text, %s) DESC, candidate_id LIMIT %s"
    else:
        raise ValueError(f"알 수 없는 PostgreSQL lane입니다: {kind}/{column}")
    with connection.cursor() as cursor:
        parameters = (size, query, query, size) if kind == "fts" else (size, query, size)
        cursor.execute(statement, parameters)
        return tuple(row[0] for row in cursor.fetchall())


def _plans(
    connection: psycopg.Connection[Any], case: RetrievalCase, *, pg_bigm: bool
) -> dict[str, tuple[str, ...]]:
    analyzer = KoreanLexicalAnalyzer(DICTIONARY)
    lexical = analyzer.analyze(case.query).lexical_text
    statements = {
        "trgm_raw": "EXPLAIN (FORMAT JSON) SELECT candidate_id FROM retrieval ORDER BY content <-> %s LIMIT 12",
        "fts_kiwi": "EXPLAIN (FORMAT JSON) SELECT candidate_id FROM retrieval WHERE to_tsvector('simple', lexical_text) @@ plainto_tsquery('simple', %s) ORDER BY ts_rank_cd(to_tsvector('simple', lexical_text), plainto_tsquery('simple', %s)) DESC LIMIT 12",
    }
    if pg_bigm:
        statements["bigm_top_k"] = (
            "EXPLAIN (FORMAT JSON) SELECT candidate_id FROM retrieval ORDER BY bigm_similarity(content, %s) DESC LIMIT 12"
        )
        statements["bigm_threshold"] = (
            "EXPLAIN (FORMAT JSON) SELECT candidate_id FROM retrieval WHERE content =%% %s"
        )
    output: dict[str, tuple[str, ...]] = {}
    with connection.cursor() as cursor:
        cursor.execute("SET LOCAL enable_seqscan = off")
        for name, statement in statements.items():
            parameters = (lexical, lexical) if name == "fts_kiwi" else (case.query,)
            cursor.execute(statement, parameters)
            plan = _first(cursor)[0]["Plan"]
            output[name] = tuple(_plan_nodes(plan))
    return output


def _plan_nodes(plan: dict[str, Any]) -> list[str]:
    nodes = [str(plan["Node Type"])]
    for child in plan.get("Plans", []):
        nodes.extend(_plan_nodes(child))
    return nodes


def _quality(
    cases: tuple[RetrievalCase, ...], rankings: tuple[tuple[str, ...], ...], size: int
) -> dict[str, Any]:
    observations = tuple(
        RetrievalObservation(case.case_id, size, frozenset({case.target_id}), ranking)
        for case, ranking in zip(cases, rankings, strict=True)
    )
    quality = asdict(measure_retrieval(observations))
    quality["recall_at"] = dict(quality["recall_at"])
    quality["ndcg_at"] = dict(quality["ndcg_at"])
    return quality


def _summary(lanes: dict[str, Any]) -> dict[str, Any]:
    return {
        name: {
            "r@6": metrics["recall_at"][6],
            "mrr": metrics["reciprocal_rank"],
            "elapsed_ms": metrics["elapsed_ms"],
        }
        for name, metrics in lanes.items()
    }


if __name__ == "__main__":
    main()
