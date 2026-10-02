"""주장 판정을 받을 케이스를 결정적으로 고르는지 봅니다."""

from benchmarks.grading.claims.sampling import ClaimSampling


def test_표본_없으면_모든_케이스를_고른다() -> None:
    assert ClaimSampling().select(["b", "a"]) == frozenset({"a", "b"})


def test_등급만이면_아무_케이스도_고르지_않는다() -> None:
    assert ClaimSampling(cases=0).select(["b", "a"]) == frozenset()


def test_표본은_요청한_수만큼_고른다() -> None:
    assert len(ClaimSampling(cases=2, seed=7).select(["a", "b", "c", "d", "e"])) == 2


def test_표본은_케이스_순서와_무관하게_같다() -> None:
    sampling = ClaimSampling(cases=2, seed=7)
    assert sampling.select(["e", "d", "c", "b", "a"]) == sampling.select(["a", "b", "c", "d", "e"])


def test_같은_케이스가_여러_줄이어도_한_번만_센다() -> None:
    assert ClaimSampling(cases=2, seed=7).select(["a", "a", "b"]) == frozenset({"a", "b"})


def test_시드가_다르면_다른_표본일_수_있다() -> None:
    cases = [f"case-{n:02d}" for n in range(20)]
    picked = {ClaimSampling(cases=3, seed=seed).select(cases) for seed in range(5)}
    assert len(picked) > 1
