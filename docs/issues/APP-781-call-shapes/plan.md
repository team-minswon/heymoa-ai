# APP-781 갈래 B — 회의 뒤 분석 호출 넷의 출력 모양

부모 APP-774. 사용자 결정: 「터지지 않는 구조」 — 모델 출력이 틀려도 호출 전체가 실패하지 않고
틀린 항목만 버린다. 최악은 지금 동작. 안건 요약 셋(agenda-segmentation·reading·decision-synthesis)과
`meeting.py` 의 `_generate`·`_invoke`, `infrastructure/llm/template.py` 는 다른 갈래 몫이라 건드리지 않는다.

## 항목 하나가 틀리면 (전 → 후)

| 호출 | 틀린 자리 | 전 | 후 |
|---|---|---|---|
| RELATIONS | 항목이 스키마를 어김(enum·타입·칸) | `_parse` 의 통째 검증 → 영역 실패 | 그 항목만 버림, 목록의 관계 종류로 `DroppedRelation` |
| RELATIONS | 표 밖 라벨·근거·종류·철회 | `screen_relations` 가 항목 단위로 버림 | 그대로 |
| EVALUATION | 항목이 스키마를 어김 | 영역 실패 | 그 관찰만 버림 |
| EVALUATION | 표 밖 라벨·근거 번호, 빈 관찰, 근거 없는 관찰 | 어댑터 `to_result` 의 `ValueError` → 영역 실패 | `screen_evaluation` 이 그 관찰만 버림 |
| 담당 매핑 | 항목이 스키마를 어김 | 호출 실패 → 선택 결과라 전부 미정 | 그 판정만 버림 |
| 담당 매핑 | 번호·날짜·담당 | `screen_assignments` 가 항목 단위 | 그대로 |
| 프로젝트 대비 | 항목이 스키마를 어김 | 호출 실패 → 빈 초안 | 그 판정만 버림 |
| 프로젝트 대비 | 라벨·번호·방향 | `screen_project_relations` 가 항목 단위 | 그대로 |

전부 틀리면 지금 동작이다. 스키마를 어긴 항목만 있고 남은 것이 없으면 통째로 검증해 지금처럼 실패하고,
평가 관찰을 다 버려 평가 불가 사유도 없으면 `EvaluationResult` 불변식이 영역을 실패시킨다.
봉투(목록 칸이 빠지거나 남는 것, 스칼라 칸)는 그대로 엄격하다.

## 결정

1. 항목 격리는 출력 모델의 바탕 `ItemListOutput`(`infrastructure/agent/analysis/output_items.py`)이
   wrap validator 로 한다. JSON schema 는 그대로이고 `_parse` 는 손대지 않는다. 실시간 lane 의
   `parse_output` 과 같은 "봉투는 엄격, 항목은 하나씩" 이다
2. 버린 수는 초안 값(`rejected`)으로 넘기고 세 선별이 기존 `Dropped*` 에 사유
   `REJECTED_BY_SCHEMA` 로 더한다. 관측은 기존 선별 로그(`_report_dropped`)가 그린다
3. 평가도 관계처럼 라벨 그대로의 초안(`EvaluationDrafts`)을 내고 application `screen_evaluation` 이
   해석한다. 그래서 port `generate_region` 은 `RelationDrafts | EvaluationDrafts`,
   `generate_assignments` 는 `AssignmentDrafts` 를 돌려준다. `validate_evaluation` 은 지웠다 —
   입력에서 되돌린 참조라 입력 밖일 수 없다
4. 입력 범위 enum(라벨·번호를 스키마에서 막기)은 하지 않았다. 호출마다 스키마를 만들어야 해
   `meeting.py` 의 호출 자리를 바꾸는데 그 자리를 그래프 갈래가 바꾸고, 표 밖 라벨·번호는 이미
   항목 단위로 버려져 호출을 떨어뜨리지 않는다

## 바꾼 파일

- `infrastructure/agent/analysis/output_items.py` (새) · `meeting_output.py` · `assignment_output.py` ·
  `project_relation_output.py` · `meeting.py`(`generate_region`·`generate_assignments` 반환형 두 줄)
- `application/dto/meeting_analysis/result.py` · `assignment.py` · `project_relation.py`
- `application/interfaces/meeting_analysis.py`
- `application/services/meeting_references.py` · `meeting_assignments.py` ·
  `meeting_project_relations.py` · `meeting_relations_generation.py` · `meeting_generation.py`
