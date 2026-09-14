"""연구 보고서 `report.md` 를 씁니다. 시각은 manifest 에서만 옵니다 — 같은 발행이면 바이트까지 같아야 합니다.

여기는 절 순서와 머리·실험군·지표 정의 절을 갖고, 관측·결과물·해석은 `findings`, 재현·한계는 `provenance` 가 갖습니다.
"""

import json

from benchmarks.report.publication.contents import NOT_RECORDED, Publication, to_record_text
from benchmarks.report.publication.markdown.findings import (
    example_lines,
    interpretation_lines,
    observation_lines,
)
from benchmarks.report.publication.markdown.provenance import limit_lines, reproduction_lines
from benchmarks.report.sections import difference_table, judge_check_lines

__all__ = ["render_publication"]


def render_publication(publication: Publication) -> str:
    """머리·실험군·지표 정의·관측·결과물·해석·판정자 검증·재현·한계 순서입니다."""
    return "\n".join(
        [
            *_head(publication),
            *_groups(publication),
            *_definitions(publication),
            *observation_lines(publication),
            *example_lines(publication),
            *interpretation_lines(publication),
            "## 판정자 검증",
            "",
            *judge_check_lines(publication.verification),
            "",
            *reproduction_lines(publication),
            *limit_lines(publication),
        ]
    )


def _head(publication: Publication) -> list[str]:
    side = publication.candidate
    experiment = side.experiment
    criteria = experiment.criteria
    status = "미해석" if publication.uninterpreted_measures else "해석됨"
    record = side.record
    dirty = " (미커밋 변경 있음)" if record.code_dirty else ""
    judge = (side.grading or {}).get("judge_model") or "채점 안 함"
    lines = [
        f"# {experiment.name} 연구 보고서 ({status})",
        "",
        f"- 질문: {criteria.question if criteria else NOT_RECORDED}",
        f"- 판정선: {criteria.metric} · {criteria.decision} · 표본 하한 {criteria.n_min}"
        if criteria
        else f"- 판정선: {NOT_RECORDED}",
        f"- 유형·변수: {experiment.kind} · {experiment.variable}",
        f"- 시각: {to_record_text(record.started_at)} ~ {to_record_text(record.finished_at)}",
        f"- 코드 커밋: {to_record_text(record.code_rev)}{dirty}",
        f"- 프롬프트 지문: {to_record_text(record.prompt_hashes)}",
        f"- 프롬프트 원천: {to_record_text(record.prompt_sources)}",
        f"- 정책 지문: {to_record_text(record.policy_hashes)}",
        f"- 판정자: {judge} · {publication.verification.verification}",
    ]
    return [*lines, *_differences(publication), ""]


def _differences(publication: Publication) -> list[str]:
    baseline, alignment = publication.baseline, publication.alignment
    if baseline is None or alignment is None:
        return []
    undeclared = ", ".join(difference.field for difference in alignment.undeclared_differences)
    return [
        f"- 기준선: `{baseline.folder.name}`",
        f"- 선언 밖 차이: {undeclared or '없음'}",
        "",
        *difference_table(alignment),
    ]


def _groups(publication: Publication) -> list[str]:
    side = publication.candidate
    card = publication.card
    record = side.record
    call_sites = record.call_sites
    correspondence = record.correspondence
    return [
        "## 실험군과 데이터셋",
        "",
        "| 조건 | 덮어쓰기 | 모델 설정 | 제품 대응 |",
        "|---|---|---|---|",
        *(
            f"| {condition.name} | {_cell(condition.overrides) or '배포 그대로'} "
            f"| {_cell(call_sites.get(condition.name)) or NOT_RECORDED} "
            f"| {_cell(correspondence.get(condition.name)) or NOT_RECORDED} |"
            for condition in side.experiment.conditions
        ),
        "",
        f"- 데이터셋: `{card.name}` · {card.size} {card.unit} · {card.tier} · {card.license}",
        f"- 출처: {_one_line(card.source)}",
        f"- 재배포: {'가능' if card.redistributable else '불가 — 본문 예시를 싣지 않음'}",
        f"- 표본 언어: {publication.measured.language}",
        f"- 표본 수: 기대 {record.expected} · 나옴 {record.actual} "
        f"· 실패 {record.failed} · 못 돎 {record.aborted}",
        f"- 읽은 자리: {to_record_text(record.dataset_origin)}",
        f"- 데이터셋 지문: {to_record_text(record.dataset_fingerprint)}",
        f"- 표본 분할: {_split(record.sample_split)}",
        "",
    ]


def _split(split: dict[str, str | None]) -> str:
    """분할 이름을 못 정했으면 이유를 같이 싣습니다. 이름 없는 표본을 `bench` 로 읽지 않게 합니다."""
    if not split:
        return NOT_RECORDED
    name = split.get("name") or f"이름 없음({split.get('reason') or NOT_RECORDED})"
    return f"{name} · 케이스 목록 지문 {split.get('cases_sha') or NOT_RECORDED}"


def _definitions(publication: Publication) -> list[str]:
    measured = publication.measured
    changed = f" (초기값에서 바꿈: {measured.bands_reason})" if measured.bands_reason else ""
    rows = []
    for measure in measured.measures:
        band = publication.bands.get(measure.name)
        if band is None:
            rows.append(
                f"| {measure.name} | {measure.layer} | {measure.unit} | — | — | — | — | 구간 없음 |"
            )
            continue
        better = "높을수록" if band.higher_is_better else "낮을수록"
        relative = "배수" if band.relative else "값"
        rows.append(
            f"| {measure.name} | {measure.layer} | {measure.unit} | {better} | {band.good} "
            f"| {band.bad} | {relative} | {band.source} |"
        )
    return [
        "## 지표 정의",
        "",
        f"구간 파일 `{measured.bands}`{changed}. 층 0 은 구조, 1 은 규칙, 2 는 판정자입니다.",
        "",
        "| 지표 | 층 | 단위 | 좋은 쪽 | 양호 | 불량 | 기준 | 출처 |",
        "|---|---|---|---|---|---|---|---|",
        *rows,
        "",
    ]


def _cell(value: object) -> str:
    """표 한 칸입니다. 비었으면 빈 문자열이라 부르는 쪽이 대신 적을 말을 고릅니다."""
    if not value:
        return ""
    text = (
        value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, sort_keys=True)
    )
    return _one_line(text).replace("|", "\\|")


def _one_line(text: str) -> str:
    return " ".join(text.split())
