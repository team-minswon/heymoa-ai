from pathlib import Path

from benchmarks.retrieval.corpus import load_app600_pilot

ROOT = Path(__file__).parents[4]
TC39 = Path("/home/min/Projects/HeyMoa/datasets-store/tc39-notes")


def test_holdout_없이_공개_distractor_500건을_조립합니다() -> None:
    cases, documents = load_app600_pilot(ROOT, TC39)

    assert len(cases) == 24
    assert len(documents) == 500
    assert {item.source for item in cases} == {
        "mixed-workspace",
        "synthetic-live-meetings-22",
    }
    assert {item.source for item in documents} == {
        "curated-korean",
        "dev-synthetic",
        "tc39-public",
    }
    assert {item.target_id for item in cases} <= {item.candidate_id for item in documents}


def test_candidate_pool은_100_300_500으로_재현됩니다() -> None:
    cases, documents = load_app600_pilot(ROOT, TC39)

    for size in (100, 300, 500):
        selected = documents[:size]
        assert len(selected) == size
        assert {item.target_id for item in cases} <= {item.candidate_id for item in selected}
