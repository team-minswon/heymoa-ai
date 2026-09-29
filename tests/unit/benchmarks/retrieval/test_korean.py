from pathlib import Path

from benchmarks.retrieval.korean import KoreanLexicalAnalyzer

ROOT = Path(__file__).parents[4]
DICTIONARY = ROOT / "benchmarks/retrieval/resources/heymoa-dictionary.txt"


def test_품사정책과_사용자사전을_같은_contract로_적용합니다() -> None:
    analyzer = KoreanLexicalAnalyzer(DICTIONARY, num_workers=1)

    result = analyzer.analyze("김민수가 APP-601 배포 계획을 내일까지 작성하기로 했다.")

    assert result.lexical_text == "김민수 app-601 배포 계획 내일 작성 하"
    assert "kiwi-0.23.2+heymoa-lexical-pilot-v1+dict-" in result.analyzer_version


def test_batch와_단일_분석이_같습니다() -> None:
    analyzer = KoreanLexicalAnalyzer(DICTIONARY, num_workers=1)
    texts = ("오류율은 3%입니다.", "김민수가 배포합니다.")

    assert analyzer.analyze_batch(texts) == tuple(analyzer.analyze(text) for text in texts)
