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

## 평가 루브릭 고정과 관측

운영 덤프에서 할 일 126개 중 96개가 담당·기한이 비었고 그 대부분이 애초에 할 일이 아니었다. 빈칸을 코드가 세어
관찰로 내면 할 일이 아닌 것을 "담당을 정하라"고 권하게 된다. 그래서 판정은 모델에 두고 **기준만 고정**한다.

| 무엇 | 스위치 끔(기본) | 스위치 켬(`evaluation.fixed_rubric`) |
|---|---|---|
| 평가 지시 | 지금 그대로(바이트까지 같다) | 지시 뒤에 루브릭(축별 고칠 것·확인할 것, 묶음 규칙, 결정 정의)을 붙인다 |
| `criteria` | 모델 서술 | 코드가 `루브릭 {version} — 축 셋, 고칠 것·확인할 것만 관찰` |
| `scope` | 모델 서술 | 코드가 `명제 N개(결정 a·할 일 b…), 발화 M개` |
| 관측 | 켬 | 켬 |

1. 루브릭은 `meeting-analysis.yml` 의 `evaluation.rubric`(version·축별 label·needs_fix·check)이다. 정책이
   세 축을 다 요구한다. 결정의 정의는 `live.yml` 의 `judge.criteria.DECISION` 을 조립이 생성기에 주입해
   렌더한다 — 같은 문장을 두 벌 두지 않는다. 루브릭을 켰는데 결정 정의가 없으면 조립에서 거절한다
2. 루브릭 렌더(`render_rubric`)는 `infrastructure/rendering/meeting.py`, 지시 뒤에 붙이는 것은 생성기의
   평가 배치(`_rubric_layout`)다. `template.py`·`_invoke` 는 안 고쳤다
3. 관측은 `AgendaRoute.report` 와 같은 모양이다. application 이 `EvaluationReport`(루브릭 버전·축별 관찰 수·
   버린 관찰의 축과 사유 코드·평가 불가)를 만들어 주입받은 `report` 에 넘기고, 어댑터
   `MeetingAnalysisObserver.report_evaluation` 이 로그와 지표를 그린다. application 의 평가 선별 로그는 지웠다.
   버린 사유 문장은 모델이 지은 라벨을 담을 수 있어 사유 코드(`ObservationDrop`)만 싣는다
   관찰을 다 버려 평가 결과가 서지 않는 판도 `EvaluationRejectedError` 가 버린 관찰을 실어 와서, 영역은
   실패하되 버린 축과 사유는 관측에 남는다
4. **보류: 할 일마다 담당·기한이 비었는지를 사실로 입력에 넣는 것.** 회의 입력(`MeetingInput`·계약의
   요청 본문)에는 담당·기한이 없고, 그 값은 같은 판의 RELATIONS(담당 매핑)가 만든다. 평가는 관계를 기다리지
   않고 함께 돌아서 그 값을 읽을 수 없다. 넣으려면 루브릭을 켠 판에서 평가를 관계 뒤로 옮겨야 하고, 그것은
   평가 지연과 관계 실패 전파가 걸린 결정이라 따로 정한다

되돌리는 조건: 루브릭을 켠 판의 관찰이 끈 판보다 사람이 읽기에 나쁘거나(같은 회의 맞대기), 축별 관찰 수가
한 축에 몰려 다른 축을 잃으면 스위치를 끈다. 끄면 지시·입력·출력이 이 단계 전과 같다.

피어 리뷰(Codex, 루브릭 diff): 조립이 스위치를 보기 전에 결정 정의를 직접 조회해 정의가 없는 정책에서 기동이 실패하던 것을 고쳤다. 관찰이 전부 스키마를 어긴 판은 출력 검증이 통째로 실패해 버린 관찰이 관측에 안 남는다 — 운영 게이트웨이 strict 모드에서는 스키마 위반이 오지 않아 받아 두고, 모델을 바꿀 때 다시 본다.

## 나뉜 안건의 조각 결론 대조 (G12)

명제가 `max_unit_proposals`(12)를 넘는 안건은 처리 단위 여럿으로 나뉘어 병렬로 해석되고, 조각끼리 서로를 못 봐
같은 대상에 다른 결론을 낸다(TS3006d 안건 1: 한 조각 "일반 배터리", 다른 조각 "손 발전기"). 우리 회의 안건의
32~39% 가 나뉜다. 근거는 `quality-bigtest` 보고와 `bigpicture/gaps.md` G12.

```mermaid
flowchart LR
    R["해석<br/>처리 단위마다"] --> G["gather"]
    G -->|"결론이 두 조각 이상인 안건마다"| RC["대조<br/>호출 하나"]
    G -->|"나뉜 안건 없음·끔"| ST["settle"]
    RC -->|"실패: 조각 그대로"| ST
    ST --> A["조립"]
```

1. **해석 뒤 대조 노드.** 같은 안건의 조각 결론을 조각 순으로 이어 `C1…` 로 번호 매겨 한 호출에 싣고, 같은 대상에
   다른 결론인 짝 `(earlier, later, note)` 만 받는다. 번호는 enum 이다. application(`meeting_agenda_reconciliation`)이
   앞 결론을 결론에서 빼고 `note` 를 그 조각 설명 끝에 붙인다(바뀐 결정). 뒤 결론이 이긴다 — 나중 발화가 최종이다
2. **틀린 항목만 버린다.** 범위 밖 번호(스키마가 막음), 앞이 뒤보다 뒤인 짝은 그 항목만 버린다. 같은 앞 결론을 여러
   짝이 가리키면 가장 뒤 결론과의 짝만 남긴다(경위가 최종 결론까지 와야 한다. TS3006d 에서 "방안 제시" 짝이 먼저 와
   최종 짝을 밀어냈다). 버린 항목은 `DroppedItems.reconciliation` 으로 센다. 호출이 실패·시간 초과면 조각 해석을 그대로 둔다 — 최악이 지금 동작이다
3. **나뉘지 않은 안건은 대조를 지나지 않는다.** 결론이 한 조각에서만 나온 안건도 대조하지 않는다(모순이 날 자리가 없다)
4. **조립은 한 번.** 종합을 해석과 동시에 돌리면 조립이 `["settle", "synthesize"]` 기다림 간선으로 둘 다 기다린다.
   간선 둘로 두면 조립이 대조 전에 한 번 더 돈다(테스트가 잡는다). 종합이 해석 뒤면 대조한 결론을 받는다
5. **이전 후보(`exp/quality-g12` 697f088a)를 쓰지 않은 이유.** 앞 조각 입력에 뒤 조각 결정·할 일을 싣는 방식은 모든 나뉜
   안건의 해석 입력을 늘리고 해석 프롬프트를 바꾸며, 앞 조각 모델이 뒤 명제를 결론에 옮겨 적는 새 오류를 연다.
   대조는 나뉜 안건에만 호출 하나를 더하고, 실패하면 지금과 같다
6. **"미결로 올리기" 는 하지 않았다.** 뒤 결론이 이긴다는 규칙 하나로 정했다. 뒤 결론이 확정이 아닌 경우가 실측에서
   보이면 출력에 판정 칸을 더한다

| 자리 | 무엇 |
|---|---|
| 정책 | `agenda_summary.reconcile_split_conclusions: true`, 호출 `agenda_reconciliation`(luna·low·60초) |
| 프롬프트 | `meeting/agenda-reconciliation` |
| 관측 | `agenda_unit{stage=reconciliation}` = 대조한 안건 수, `agenda_fallback{stage=reconciliation}`, `agenda_changed_conclusion`, 로그의 `reconciled`·`changed_conclusions`, 벤치마크 기록 `agenda.reconciliations`·`changed_conclusions` |

되돌리는 조건: 켠 판과 끈 판을 같은 회의로 맞대어 바꾼 결론이 틀린 경우(실제로는 같은 대상이 아니거나 앞 결론이
최종)가 바로잡은 경우보다 많거나, Summary p95 가 대조 호출만큼 늘어 목표를 넘으면 스위치를 끈다. 끄면 지금 동작과 같다.
