"""채팅의 정답 회수율·거짓 부재율을 규칙 층 판정에서 세고, 등급보다 앞에 싣는지 봅니다."""

from pathlib import Path

from benchmarks.grading.grades import RuleCheckLog, RuleCheckRecord
from benchmarks.report.measures.folder import measure_folder
from benchmarks.report.measures.measure import Measure
from benchmarks.report.measures.quality import answer_measures, rule_measures
from tests.paths import DATASETS
from tests.unit.benchmarks.report.folders import make_folder


def _check(rule: str, verdict: str, unit: str = "turn-1") -> RuleCheckRecord:
    return RuleCheckRecord("baseline", "c", rule, unit, verdict, "", False)


def _named(measures: tuple[Measure, ...], name: str) -> Measure:
    return next(measure for measure in measures if measure.name == name)


def test_정답_회수율은_판정한_턴_가운데_회수한_비율이다() -> None:
    records = (_check("recall", "satisfied"), _check("recall", "violation", "turn-2"))
    assert _named(answer_measures(records), "정답 회수율").value == 0.5


def test_실패해_판정_못_한_턴은_분모가_아니라_결측이다() -> None:
    records = (_check("recall", "satisfied"), _check("recall", "not_applied", "turn-2"))
    measure = _named(answer_measures(records), "정답 회수율")
    assert (measure.value, measure.valid, measure.missing) == (1.0, 1, 1)


def test_거짓_부재율은_위반한_턴의_비율이다() -> None:
    records = (_check("false_absence", "violation"), _check("false_absence", "satisfied", "t2"))
    assert _named(answer_measures(records), "거짓 부재율").value == 0.5


def test_정답_회수를_판정하지_않은_기록은_0이_아니라_결측이다() -> None:
    assert _named(answer_measures(()), "정답 회수율").value is None


def test_정답_회수_판정은_규칙_판정_수에_섞지_않는다() -> None:
    records = (_check("recall", "satisfied"), _check("expectation", "satisfied", "case"))
    assert _named(rule_measures(records), "규칙 통과 수").value == 1.0


def test_채팅_보고서는_정답_회수율을_등급보다_앞에_싣는다(tmp_path: Path) -> None:
    folder = make_folder(
        tmp_path, "e1", workflow="chat", dataset="chatbot-golden-11", grades=(5, 4)
    )
    RuleCheckLog(folder).append(_check("recall", "satisfied"))
    names = [measure.name for measure in measure_folder(folder, DATASETS).measures]
    assert names.index("정답 회수율") < names.index("등급 평균")


def test_채팅의_등급_평균은_보조_지표로_적힌다(tmp_path: Path) -> None:
    folder = make_folder(tmp_path, "e1", workflow="chat", dataset="chatbot-golden-11", grades=(5,))
    measure = _named(measure_folder(folder, DATASETS).measures, "등급 평균")
    assert measure.reason.startswith("보조")
