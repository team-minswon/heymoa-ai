"""Retrieval ranking을 공통 지표와 hybrid report로 바꿉니다."""

import time
from dataclasses import asdict
from pathlib import Path
from typing import Any

from benchmarks.grading.retrieval import RetrievalObservation, measure_retrieval
from benchmarks.retrieval.corpus import CandidateDocument, RetrievalCase
from benchmarks.retrieval.korean import KoreanLexicalAnalyzer
from benchmarks.retrieval.rankers import lexical_rankings, reciprocal_rank_fusion

__all__ = ["hybrid_report", "kiwi_lexical_report", "lexical_report", "quality_report"]


def lexical_report(
    cases: tuple[RetrievalCase, ...],
    documents: tuple[CandidateDocument, ...],
    pool_sizes: tuple[int, ...],
) -> dict[str, Any]:
    output: dict[str, Any] = {}
    for size in pool_sizes:
        selected = documents[:size]
        started = time.perf_counter()
        per_case = tuple(lexical_rankings(case.query, selected) for case in cases)
        elapsed = (time.perf_counter() - started) * 1000
        names = tuple(per_case[0])
        for name in names:
            rankings = tuple(item[name] for item in per_case)
            output[f"{name}@{size}"] = quality_report(cases, rankings, size) | {
                "elapsed_ms": elapsed,
                "latency_basis": "all lexical arms in one local batch",
            }
        fused = tuple(
            reciprocal_rank_fusion(tuple(item[name] for name in names)) for item in per_case
        )
        output[f"lexical-rrf@{size}"] = quality_report(cases, fused, size)
    return output


def kiwi_lexical_report(
    cases: tuple[RetrievalCase, ...],
    documents: tuple[CandidateDocument, ...],
    dictionary: Path,
    pool_sizes: tuple[int, ...],
) -> dict[str, Any]:
    analyzer = KoreanLexicalAnalyzer(dictionary)
    analyzed_documents = analyzer.analyze_batch(tuple(item.text for item in documents))
    analyzed_queries = analyzer.analyze_batch(tuple(item.query for item in cases))
    transformed_documents = tuple(
        CandidateDocument(item.candidate_id, analysis.lexical_text, item.source)
        for item, analysis in zip(documents, analyzed_documents, strict=True)
    )
    transformed_cases = tuple(
        RetrievalCase(
            item.case_id, analysis.lexical_text, item.target_id, item.source, item.difficulty
        )
        for item, analysis in zip(cases, analyzed_queries, strict=True)
    )
    output = lexical_report(transformed_cases, transformed_documents, pool_sizes)
    output["contract"] = {
        "analyzer_version": analyzed_documents[0].analyzer_version,
        "same_analyzer_for_query_and_document": True,
        "term_deduplication": False,
    }
    return output


def hybrid_report(
    cases: tuple[RetrievalCase, ...],
    documents: tuple[CandidateDocument, ...],
    vector_rankings: tuple[tuple[str, ...], ...],
    size: int,
    dictionary: Path,
) -> dict[str, Any]:
    raw = tuple(lexical_rankings(case.query, documents) for case in cases)
    analyzer = KoreanLexicalAnalyzer(dictionary)
    analyzed = analyzer.analyze_batch(tuple(item.text for item in documents))
    kiwi_documents = tuple(
        CandidateDocument(item.candidate_id, row.lexical_text, item.source)
        for item, row in zip(documents, analyzed, strict=True)
    )
    kiwi_queries = analyzer.analyze_batch(tuple(item.query for item in cases))
    kiwi = tuple(lexical_rankings(query.lexical_text, kiwi_documents) for query in kiwi_queries)
    bigram = tuple(
        reciprocal_rank_fusion((vector, lexical["bigm-reference"]))
        for vector, lexical in zip(vector_rankings, raw, strict=True)
    )
    kiwi_bm25 = tuple(
        reciprocal_rank_fusion((vector, lexical["bm25-reference"]))
        for vector, lexical in zip(vector_rankings, kiwi, strict=True)
    )
    return {
        "vector+bigm-reference": quality_report(cases, bigram, size),
        "vector+kiwi-bm25-reference": quality_report(cases, kiwi_bm25, size),
    }


def quality_report(
    cases: tuple[RetrievalCase, ...], rankings: tuple[tuple[str, ...], ...], size: int
) -> dict[str, Any]:
    observations = tuple(
        RetrievalObservation(case.case_id, size, frozenset({case.target_id}), ranking)
        for case, ranking in zip(cases, rankings, strict=True)
    )
    quality = asdict(measure_retrieval(observations))
    quality["recall_at"] = dict(quality["recall_at"])
    quality["ndcg_at"] = dict(quality["ndcg_at"])
    quality["source_slices"] = {
        source: _slice_quality(cases, observations, source)
        for source in sorted({item.source for item in cases})
    }
    return quality


def _slice_quality(
    cases: tuple[RetrievalCase, ...],
    observations: tuple[RetrievalObservation, ...],
    source: str,
) -> dict[str, Any]:
    selected = tuple(
        observation
        for case, observation in zip(cases, observations, strict=True)
        if case.source == source
    )
    measured = measure_retrieval(selected)
    return {
        "cases": measured.cases,
        "recall_at": dict(measured.recall_at),
        "mrr": measured.reciprocal_rank,
    }
