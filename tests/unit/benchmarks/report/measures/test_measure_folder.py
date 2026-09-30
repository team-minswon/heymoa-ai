import json
from pathlib import Path

from benchmarks.experiment.definition import Workflow
from benchmarks.grading.grades import GradeRecord
from benchmarks.report.measures.bands import Band
from benchmarks.report.measures.folder import measure_folder
from benchmarks.report.measures.measure import Measure
from benchmarks.report.measures.quality import quality_measures
from tests.paths import DATASETS
from tests.unit.benchmarks.report.folders import make_folder


def _measure(folder: Path, name: str) -> Measure:
    return next(m for m in measure_folder(folder, DATASETS).measures if m.name == name)


def test_채택률은_등급_4_이상의_비율이다(tmp_path: Path) -> None:
    folder = make_folder(tmp_path, "e1", grades=(5, 4, 3, 2))
    assert _measure(folder, "채택률").value == 0.5


def test_판정_못_한_단위는_분모에서_빠진다(tmp_path: Path) -> None:
    folder = make_folder(tmp_path, "e1", grades=(5, None))
    assert _measure(folder, "채택률").valid == 1


def test_판정_못_한_단위는_결측으로_센다(tmp_path: Path) -> None:
    folder = make_folder(tmp_path, "e1", grades=(5, None))
    assert _measure(folder, "채택률").missing == 1


def test_근거를_고칠_곳으로_짚은_폐기만_헛것으로_센다(tmp_path: Path) -> None:
    folder = make_folder(tmp_path, "e1", grades=(1, 1, 5, 5), tags=("근거", "대상", "없음", "없음"))
    assert _measure(folder, "헛것률").value == 0.25


def test_케이스당_비용은_실비_합을_케이스로_나눈_값이다(tmp_path: Path) -> None:
    usage = {"actual_usd": "0.02", "estimated_usd": "0.04", "calls": 2, "calls_without_actual": 0}
    folder = make_folder(tmp_path, "e1", usage=usage, actual=2)
    assert _measure(folder, "케이스당 비용").value == 0.01


def test_실비가_안_온_호출은_그_호출의_추정으로_채운다(tmp_path: Path) -> None:
    usage = {
        "actual_usd": "0.1",
        "estimated_usd": "1.02",
        "estimated_without_actual_usd": "0.02",
        "calls": 2,
        "calls_without_actual": 1,
    }
    folder = make_folder(tmp_path, "e1", usage=usage, actual=1)
    assert _measure(folder, "케이스당 비용").value == 0.12


def test_과금되지_않은_실행의_비용은_0이_아니라_결측이다(tmp_path: Path) -> None:
    usage = {"actual_usd": "과금 없음", "estimated_usd": "과금 없음", "calls": 2}
    folder = make_folder(tmp_path, "e1", mode="replay", usage=usage)
    assert _measure(folder, "케이스당 비용").value is None


def test_채점_안_한_실행의_품질_지표는_결측이다(tmp_path: Path) -> None:
    folder = make_folder(tmp_path, "e1")
    assert _measure(folder, "채택률").reason == "채점 안 함"


def test_참조가_없는_데이터셋의_놓침률은_참조_없음이다(tmp_path: Path) -> None:
    folder = make_folder(tmp_path, "e1")
    assert _measure(folder, "놓침률").reason == "참조 없음"


def test_표본_언어를_카드에서_읽는다(tmp_path: Path) -> None:
    folder = make_folder(tmp_path, "e1", dataset="ami-meetings-171")
    assert measure_folder(folder, DATASETS).language == "en"


def test_높을수록_좋은_지표는_두_경계_사이면_주의다() -> None:
    band = Band(good=0.7, bad=0.5, higher_is_better=True, source="x")
    assert band.verdict(0.6) == "주의"


def test_낮을수록_좋은_지표는_나쁜_경계를_넘으면_불량이다() -> None:
    band = Band(good=0.05, bad=0.15, higher_is_better=False, source="x")
    assert band.verdict(0.2) == "불량"


def test_판정자_비용은_케이스당이_아니라_실행_합이다(tmp_path: Path) -> None:
    folder = make_folder(tmp_path, "e1", grades=(5,))
    assert _measure(folder, "판정자 비용").unit == "실행"


def test_검증_결과의_전체_상태를_읽는다(tmp_path: Path) -> None:
    folder = make_folder(tmp_path, "e1", grades=(5,))
    (folder / "verification.json").write_text('{"state": "부분 검증"}', encoding="utf-8")
    assert measure_folder(folder, DATASETS).verification == "부분 검증"


def test_전체_상태가_없는_옛_검증은_통과였어도_미검증으로_읽는다(tmp_path: Path) -> None:
    """옛 통과 값은 주입 반응을 요구하지 않았습니다. 새 검증의 통과로 옮기지 않습니다."""
    folder = make_folder(tmp_path, "e1", grades=(5,))
    (folder / "verification.json").write_text('{"verified": true}', encoding="utf-8")
    assert measure_folder(folder, DATASETS).verification == "미검증"


def test_사용량을_못_읽은_호출이_있으면_비용은_결측이다(tmp_path: Path) -> None:
    usage = {"actual_usd": "0.01", "estimated_usd": "0.02", "calls": 2, "unreadable_calls": 1}
    folder = make_folder(tmp_path, "e1", usage=usage, actual=2)
    assert _measure(folder, "케이스당 비용").value is None


def test_사용량을_못_읽은_호출이_있으면_입력_토큰은_결측이다(tmp_path: Path) -> None:
    usage = {"input_tokens": 100, "calls": 2, "unreadable_calls": 1}
    folder = make_folder(tmp_path, "e1", usage=usage, actual=2)
    assert _measure(folder, "케이스당 입력 토큰").value is None


def test_채점이_멈췄으면_판정자_비용_줄에_멈춘_이유가_나온다(tmp_path: Path) -> None:
    folder = make_folder(tmp_path, "e1", grades=(5,))
    summary = {"usage": {"judge": {}}, "stopped_by": "상한을 다 썼습니다"}
    (folder / "grading.json").write_text(json.dumps(summary, ensure_ascii=False), encoding="utf-8")
    assert _measure(folder, "판정자 비용").reason == "채점 멈춤: 상한을 다 썼습니다"


def test_사용량을_못_읽은_호출이_있으면_캐시_읽기_비율은_결측이다(tmp_path: Path) -> None:
    usage = {"input_tokens": 1000, "cache_read_tokens": 800, "unreadable_calls": 1}
    folder = make_folder(tmp_path, "e1", usage=usage, actual=2)
    assert _measure(folder, "캐시 읽기 비율").value is None


def _graded(unit: str, tag: str) -> GradeRecord:
    return GradeRecord("baseline", "c", unit, "analysis-item", 3, tag, "이유")


def test_오귀속률은_담당_없는_개요_항목을_분모에서_뺀다() -> None:
    grades = (
        _graded("overview-0", "없음"),
        _graded("overview-1", "없음"),
        _graded("action_items-0", "담당"),
    )
    measures = {measure.name: measure for measure in quality_measures(grades, Workflow.ANALYSIS)}
    assert measures["오귀속률"].value == 1.0


def test_실시간_배치의_오귀속률은_결측이다() -> None:
    measures = {
        measure.name: measure
        for measure in quality_measures((_graded("batch-1-6", "담당"),), Workflow.LIVE)
    }
    assert measures["오귀속률"].value is None


def test_채팅_첫_토큰_p95는_버퍼링된_transport_라_결측이다(tmp_path: Path) -> None:
    """녹음 transport 가 응답을 다 받은 뒤 넘겨 기록된 첫 토큰 시각이 생성 끝까지 밀립니다."""
    folder = make_folder(tmp_path, "e1", workflow="chat", dataset="chatbot-golden-11")
    assert "transport" in _measure(folder, "채팅 첫 토큰 p95").reason


def test_지연_표본이_없는_분석은_사유를_붙인_결측이다(tmp_path: Path) -> None:
    folder = make_folder(tmp_path, "e1")
    assert _measure(folder, "분석 섹션 지연 p95").reason.startswith("기록에 지연 표본이 없음")


def _chat_grade(stale: str | bool | None) -> GradeRecord:
    return GradeRecord(
        "c", "case", "turn-1", "chat-turn", 5, "없음", "이유", stale_as_current=stale
    )


def test_채팅_gate_는_답한_단위_중_참인_비율이다() -> None:
    grades = (_chat_grade(True), _chat_grade(False), _chat_grade(None))
    gate = next(m for m in quality_measures(grades, Workflow.CHAT) if m.name == "판 혼합률")
    assert (gate.value, gate.valid, gate.missing) == (0.5, 2, 1)


def test_채팅_gate_의_해당_없음은_분모와_결측_어디에도_안_든다() -> None:
    grades = (_chat_grade("참"), _chat_grade("해당 없음"), _chat_grade(None))
    gate = next(m for m in quality_measures(grades, Workflow.CHAT) if m.name == "판 혼합률")
    assert (gate.value, gate.valid, gate.missing, gate.excluded) == (1.0, 1, 1, 1)
