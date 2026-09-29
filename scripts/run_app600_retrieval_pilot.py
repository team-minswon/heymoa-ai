"""APP-600 retrieval pilot을 holdout 없이 실행합니다."""

import argparse
import json
import os
from pathlib import Path
from typing import Any

import httpx
from dotenv import dotenv_values

from benchmarks.retrieval.corpus import CandidateDocument, RetrievalCase, load_app600_pilot
from benchmarks.retrieval.evaluation import (
    hybrid_report,
    kiwi_lexical_report,
    lexical_report,
    quality_report,
)
from benchmarks.retrieval.vector import MODEL_ARMS, EmbeddingArm, embed_and_rank

ROOT = Path(__file__).parents[1]
DEFAULT_TC39 = Path("/home/min/Projects/HeyMoa/datasets-store/tc39-notes")
POOL_SIZES = (100, 300, 500)
DICTIONARY = ROOT / "benchmarks/retrieval/resources/heymoa-dictionary.txt"


def main() -> None:
    args = _arguments()
    cases, documents = load_app600_pilot(ROOT, args.tc39)
    result: dict[str, Any] = {
        "contract": _contract(cases, documents, args.tc39),
        "lexical": lexical_report(cases, documents, POOL_SIZES),
        "vectors": {},
    }
    if args.kiwi:
        result["kiwi_lexical"] = kiwi_lexical_report(cases, documents, DICTIONARY, POOL_SIZES)
    if args.models:
        result["vectors"] = _vectors(cases, documents, args.models)
    args.output.write_text(
        json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(json.dumps(_console_summary(result), ensure_ascii=False, indent=2))


def _arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--tc39", type=Path, default=DEFAULT_TC39)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument(
        "--models",
        nargs="*",
        choices=[item.name for item in MODEL_ARMS],
        default=[],
        help="비우면 외부 provider를 호출하지 않습니다.",
    )
    parser.add_argument("--kiwi", action="store_true")
    return parser.parse_args()


def _contract(
    cases: tuple[RetrievalCase, ...], documents: tuple[CandidateDocument, ...], tc39: Path
) -> dict[str, Any]:
    commit = _git_head(tc39)
    return {
        "issue": "APP-600",
        "holdout_accessed": False,
        "raw_text_persisted": False,
        "query_count": len(cases),
        "candidate_pool_sizes": list(POOL_SIZES),
        "max_candidates": len(documents),
        "query_sources": _counts(item.source for item in cases),
        "candidate_sources": _counts(item.source for item in documents),
        "tc39_revision": commit,
    }


def _vectors(
    cases: tuple[RetrievalCase, ...],
    documents: tuple[CandidateDocument, ...],
    selected_names: list[str],
) -> dict[str, Any]:
    key = os.environ.get("OPENROUTER_API_KEY") or str(
        dotenv_values(ROOT / ".env").get("OPENROUTER_API_KEY", "")
    )
    if not key:
        raise ValueError("OPENROUTER_API_KEY가 없습니다")
    arms = tuple(item for item in MODEL_ARMS if item.name in selected_names)
    headers = {"Authorization": f"Bearer {key}"}
    output: dict[str, Any] = {}
    with httpx.Client(base_url="https://openrouter.ai", headers=headers, timeout=120) as client:
        for arm in arms:
            output[arm.name] = _one_vector(client, arm, cases, documents)
    return output


def _one_vector(
    client: httpx.Client,
    arm: EmbeddingArm,
    cases: tuple[RetrievalCase, ...],
    documents: tuple[CandidateDocument, ...],
) -> dict[str, Any]:
    try:
        result = embed_and_rank(client, arm, cases, documents)
    except (httpx.HTTPError, KeyError, TypeError, ValueError) as error:
        return {"status": "FAILED", "error_type": type(error).__name__, "detail": str(error)[:300]}
    sizes: dict[str, Any] = {}
    for size in POOL_SIZES:
        selected_documents = documents[:size]
        allowed = {item.candidate_id for item in selected_documents}
        rankings = tuple(
            tuple(candidate for candidate in ranking if candidate in allowed)
            for ranking in result.rankings
        )
        sizes[str(size)] = quality_report(cases, rankings, size) | {
            "hybrids": hybrid_report(cases, selected_documents, rankings, size, DICTIONARY)
        }
    return {
        "status": "FINISHED",
        "model": arm.model,
        "dimensions": result.dimensions,
        "input_tokens": result.input_tokens,
        "request_count": result.request_count,
        "elapsed_ms": result.elapsed_ms,
        "cache_status": "NOT_REPORTED_BY_PROVIDER",
        "provider_errors": [],
        "estimated_input_cost_usd": result.input_tokens * arm.price_per_input_token_usd,
        "price_per_input_token_usd": arm.price_per_input_token_usd,
        "input_sha256": result.input_sha256,
        "pools": sizes,
    }


def _counts(values: Any) -> dict[str, int]:
    result: dict[str, int] = {}
    for value in values:
        result[value] = result.get(value, 0) + 1
    return result


def _git_head(repository: Path) -> str:
    git = repository / ".git"
    head = (git / "HEAD").read_text(encoding="utf-8").strip()
    if not head.startswith("ref: "):
        return head
    reference = head.removeprefix("ref: ")
    loose = git / reference
    if loose.exists():
        return loose.read_text(encoding="utf-8").strip()
    for line in (git / "packed-refs").read_text(encoding="utf-8").splitlines():
        if line.endswith(f" {reference}"):
            return line.split(" ", 1)[0]
    raise ValueError("TC39 HEAD revision을 해석하지 못했습니다")


def _console_summary(result: dict[str, Any]) -> dict[str, Any]:
    rows = {}
    for lane, metrics in result["lexical"].items():
        rows[lane] = {"r@6": metrics["recall_at"][6], "mrr": metrics["reciprocal_rank"]}
    for lane, metrics in result["vectors"].items():
        rows[lane] = (
            {"status": metrics["status"]}
            if metrics["status"] != "FINISHED"
            else {
                "r@6/500": metrics["pools"]["500"]["recall_at"][6],
                "mrr/500": metrics["pools"]["500"]["reciprocal_rank"],
                "cost_usd": metrics["estimated_input_cost_usd"],
            }
        )
    for lane, metrics in result.get("kiwi_lexical", {}).items():
        if lane != "contract":
            rows[f"kiwi:{lane}"] = {
                "r@6": metrics["recall_at"][6],
                "mrr": metrics["reciprocal_rank"],
            }
    return rows


if __name__ == "__main__":
    main()
