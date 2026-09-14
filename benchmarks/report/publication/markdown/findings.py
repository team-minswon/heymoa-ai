"""연구 보고서의 관측·결과물·해석 절입니다."""

from collections import Counter

from benchmarks.grading.grades import GradeRecord
from benchmarks.report.measures.measure import Measure
from benchmarks.report.publication.contents import NOT_RECORDED, Example, Publication
from benchmarks.report.sections import to_value_text

__all__ = ["example_lines", "interpretation_lines", "observation_lines"]


def observation_lines(publication: Publication) -> list[str]:
    compared = publication.baseline is not None
    header = _observation_header(compared)
    rows = [
        f"| {line.candidate.name} "
        + (f"| {to_value_text(line.baseline)} " if compared else "")
        + f"| {to_value_text(line.candidate)} | {line.verdict} | {line.candidate.valid} "
        f"| {line.candidate.excluded} | {line.candidate.missing} | {line.candidate.reason or '—'} |"
        for line in publication.lines
    ]
    record = publication.candidate.record
    return [
        "## 관측",
        "",
        *header,
        *rows,
        "",
        f"- 케이스 실패 {record.failed} · 못 돈 케이스 {record.aborted} "
        f"· 카세트 없음 {record.cassette_misses}",
        f"- 주장 라벨 분포: {_measure_list(publication.claims)}",
        f"- 규칙 층: {_measure_list(publication.rules)}",
        "",
        *_grade_tables(publication.grades),
    ]


def _observation_header(compared: bool) -> list[str]:
    if compared:
        return [
            "| 지표 | 기준선 | 후보 | 판정 | 분모 | 제외 | 결측 | 사유 |",
            "|---|---|---|---|---|---|---|---|",
        ]
    return [
        "| 지표 | 값 | 판정 | 분모 | 제외 | 결측 | 사유 |",
        "|---|---|---|---|---|---|---|",
    ]


def _measure_list(measures: tuple[Measure, ...]) -> str:
    return ", ".join(f"{m.name} {to_value_text(m)}" for m in measures) or NOT_RECORDED


def _grade_tables(grades: tuple[GradeRecord, ...]) -> list[str]:
    """조건마다 등급 분포와 고칠 곳(실패 유형)별 건수입니다."""
    conditions = sorted({grade.condition for grade in grades})
    counts = Counter((grade.condition, grade.grade) for grade in grades)
    tags = Counter((grade.condition, grade.fix_tag) for grade in grades if grade.grade is not None)
    return [
        "| 조건 | 5 | 4 | 3 | 2 | 1 | 결측 |",
        "|---|---|---|---|---|---|---|",
        *(
            f"| {name} | "
            + " | ".join(str(counts[(name, value)]) for value in (5, 4, 3, 2, 1, None))
            + " |"
            for name in conditions
        ),
        "",
        "| 조건 | 고칠 곳 | 건수 |",
        "|---|---|---|",
        *(f"| {name} | {tag} | {count} |" for (name, tag), count in sorted(tags.items(), key=str)),
        "",
    ]


def example_lines(publication: Publication) -> list[str]:
    lines = ["## 결과물", "", f"- 후보 결과 폴더 지문: `{publication.candidate.fingerprint}`"]
    if publication.baseline is not None:
        lines.append(f"- 기준선 결과 폴더 지문: `{publication.baseline.fingerprint}`")
    lines.append("")
    if not publication.examples:
        return [*lines, "실을 예시가 없습니다.", ""]
    if not publication.card.redistributable:
        return [*lines, *_example_ids(publication.examples)]
    return [*lines, *_example_bodies(publication.examples)]


def _example_ids(examples: tuple[Example, ...]) -> list[str]:
    return [
        "재배포할 수 없는 데이터셋이라 본문 대신 판정 단위 id 와 content_sha 만 싣습니다.",
        "",
        "| 조건 | 케이스 | 판정 단위 | 등급 | content_sha |",
        "|---|---|---|---|---|",
        *(
            f"| {e.grade.condition} | {e.grade.case_id} | {e.grade.unit_id} "
            f"| {e.grade.grade} | {e.content_sha} |"
            for e in examples
        ),
        "",
    ]


def _example_bodies(examples: tuple[Example, ...]) -> list[str]:
    lines: list[str] = []
    for example in examples:
        grade = example.grade
        lines += [
            f"### {grade.condition} · {grade.case_id} · {grade.unit_id} · 등급 {grade.grade}",
            "",
            "````text",
            example.body or "",
            "````",
            "",
        ]
    return lines


def interpretation_lines(publication: Publication) -> list[str]:
    caution = [line.candidate.name for line in publication.lines if line.verdict == "주의"]
    if not caution:
        return ["## 해석", "", "주의 구간에 든 지표가 없습니다.", ""]
    rows = []
    for name in caution:
        note = publication.notes.get(name)
        if note is None:
            rows.append(f"- {name}: **미해석**")
            continue
        drafted = f" (모델 초안: {note.drafted_by})" if note.drafted_by else ""
        rows.append(f"- {name}: {note.text}{drafted}")
    return ["## 해석", "", *rows, ""]
