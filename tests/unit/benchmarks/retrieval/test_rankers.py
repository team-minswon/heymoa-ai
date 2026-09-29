import pytest

from benchmarks.retrieval.corpus import CandidateDocument
from benchmarks.retrieval.rankers import lexical_rankings, reciprocal_rank_fusion


def _documents() -> tuple[CandidateDocument, ...]:
    return (
        CandidateDocument("deploy", "결제 API 배포를 금요일에 진행합니다", "test"),
        CandidateDocument("budget", "마케팅 예산을 금요일에 확정합니다", "test"),
        CandidateDocument("english", "The committee discussed a deployment proposal", "test"),
    )


def test_한국어_표면형과_bm25가_직접_target을_올립니다() -> None:
    rankings = lexical_rankings("결제 API 배포 일정", _documents())

    assert all(ranking[0] == "deploy" for ranking in rankings.values())


def test_bigram은_두_글자_표면형을_trigram과_별도_축으로_남깁니다() -> None:
    documents = (
        CandidateDocument("short", "오류율", "test"),
        CandidateDocument("other", "오류 보고", "test"),
    )

    rankings = lexical_rankings("오류율", documents)

    assert rankings["bigm-reference"][0] == "short"
    assert rankings["trgm-reference"][0] == "short"
    assert rankings["bigm-reference"] is not rankings["trgm-reference"]


def test_rrf는_각_lane의_순위만_합칩니다() -> None:
    fused = reciprocal_rank_fusion((("a", "b", "c"), ("b", "a", "c")))

    assert fused[:2] == ("a", "b")


def test_rrf는_빈_lane과_중복_candidate를_거절합니다() -> None:
    with pytest.raises(ValueError, match="하나 이상"):
        reciprocal_rank_fusion(())
    with pytest.raises(ValueError, match="중복"):
        reciprocal_rank_fusion((("a", "a"),))
