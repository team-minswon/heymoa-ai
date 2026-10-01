# APP-774 교차 리뷰

리뷰어: Codex CLI 0.158.0(`codex review`, fresh context, 반대 계열). 작성은 Claude. 입력은 공통 `codex-review-prompt.md` + 범위별 diff. diff 가 커서(74파일, 약 290KB) 인자 하나가 128KB 를 넘지 않게 세 범위로 나눠 같은 대상 SHA 에서 돌렸다.

| 회차 | 범위 | P1 | P2 | P3 | 처리 |
|---|---|---|---|---|---|
| 1 | 305ebc77..4b021366 (PR #206 base 대비 전체). 범위 셋: 회의 뒤 분석(`meeting*`·`agent/analysis/**`) · 실시간 관계(`live*`·`relations/**`) · 나머지(조립·정책·template·docs·load/replay). 세 실행 모두 exit 0 | 1 | 5 | 0 | 판정 아래. 고칠 것 2(load 측정 도구), 나머지는 반려 또는 P3 로 낮춤 |

## 1회차 지적과 판정

| 등급(리뷰어) | 자리 | 지적 | 판정 |
|---|---|---|---|
| P1 blast | `infrastructure/agent/live/relations/graph.py:79` | 같은 컴파일 그래프의 두 번째 `ainvoke` 가 반환하지 않아 `_running` 이 영구 점유된다 | **틀림.** 근거는 Codex 샌드박스(read-only)에서 테스트가 멈춘 것뿐이다. 샌드박스 밖에서 `test_같은_회의의_흐름이_돌고_있으면_겹쳐_돌리지_않고_합쳐_둡니다`·`test_도는_동안_온_닫힘은_다음_실행에서_끝점_반응을_냅니다`(둘 다 합쳐 둔 신호로 같은 그래프를 두 번 돌린다)가 3회 반복 0.9초에 통과했고, 관계 단위 77개도 3.7초에 통과했다. 반려 |
| P2 blast | `infrastructure/persistence/live/repository.py:217-218` | `ORDER BY note_id LIMIT` 이라 매번 흐름 단위로 실패하는 회의가 앞자리를 차지하면 뒤 회의가 굶는다 | **일부.** 기전은 맞다(이번 diff 의 새 질의). 다만 판정 실패는 `RelationStage.ask` 가 관계 없음으로 바꾸고 판정받음으로 적으므로(`test_신호가_없어도_폴링이_판정_안_받은_명제를_잇습니다`), 굶김은 이력 읽기·스냅숏 읽기처럼 흐름 전체가 **결정적으로** 실패하는 활성 회의가 `notes_per_tick`(8) 개 이상일 때만 생긴다. P3 로 낮춰 후속에 남긴다 |
| P2 local | `infrastructure/agent/analysis/meeting_graph.py:208-212` | gate 가 SUMMARY 를 관계 실패로 닫아도 노드 지표는 `code=none` 으로 남는다 | **일부.** 사실은 맞다. 그러나 최종 결과는 `heymoa.meeting_analysis.region` 카운터가 gate 뒤 결과로 센다(`container/lanes.py:430` → `meeting_execution.py:270`). `region.duration` 은 docstring 대로 노드 하나의 소요 시간과 그 노드의 사유라 불일치가 아니다. P3, 반려 |
| P2 local | `infrastructure/agent/analysis/meeting_graph.py:154-157` | 취소된 영역 노드는 `observe` 에 닿지 않아 표본이 없다 | **일부.** 취소 표본이 빠지는 것은 맞다. 관측 규칙이 막는 것은 취소를 `ok` 로 세는 거짓 통계인데 여기서는 세지 않을 뿐이고, 마감은 생성 단계 안에서 사유 코드로 바뀌어 취소는 워커 종료 때만 온다. P3, 후속 |
| P2 local | `tests/load/process.py:482-487` · `tests/load/run.py:211-213` | 관계 통계를 `proc<i>-db.json` 의 `relations` 로 옮겼는데 집계기는 지운 cycle 필드 `relJudged`·`relError` 를 읽어 `relationsJudged: 0` 으로 보고한다 | **맞음.** `process.py` 에 `relJudged` 를 쓰는 곳이 없고 `run.py` 는 이번 diff 에서 안 바뀌었다. 부하 측정 도구 한정이라 운영 영향은 없다. 고친다 |
| P2 local | `tests/load/process.py:170-178` | `_RelationRecorder.report_tick` 이 `report.find_error_type` 을 버린다 | **맞음.** 폴링 조회 실패가 결과 파일에 안 남는다. 측정 도구 한정. 고친다 |

리뷰어가 보고 문제를 찾지 못한 항목: 영역 결과 순서 보존(`generate_regions` 의 held/order), 관계 실패 시 SUMMARY gate, `ItemListOutput` 격리, `_Pending.add` 합치기, `container/lanes.py` Langfuse 콜백 조립, 정책 기본값(`shared_input_first: false`·`screen_lead_candidates: false`).

남은 P1·P2: 2 (load 측정 도구 둘). 고친 뒤 증분 회차, 마지막에 전체 범위 회차가 필요하다.

### 1회차 처리 — 주 세션

| 지적 | 처리 |
|---|---|
| 관계 그래프 두 번째 `ainvoke` 가 멈춤(P1) | 반려. 샌드박스 밖에서 합치기 테스트 둘이 3회 모두 통과 |
| `find_unjudged_notes` 고정 정렬(P2) | P3 로 낮춰 후속. 판정 실패는 판정받은 것으로 적혀, 흐름 전체가 결정적으로 실패하는 활성 회의가 8개 넘을 때만 생깁니다 |
| gate 뒤 노드 지표 사유, 취소된 노드 표본(P2 둘) | P3, 후속. 최종 영역 결과는 `region` 카운터가 gate 이후 값으로 셉니다 |
| 부하 도구 집계가 지운 cycle 필드를 읽음(P2) | 고침. `proc<i>-db.json` 의 `relations` 를 읽습니다. 관계 수는 이제 예열 구간을 빼지 않은 실행 전체 값입니다 |
| 부하 도구가 폴링 조회 실패를 버림(P2) | 고침. `find_error_type` 을 `failures` 에 더합니다 |

남은 P1·P2: 0

## 2회차 — `f581d254` (1회차 뒤 diff, tests/load)

- 리뷰 CLI: Codex `codex exec` read-only · 종료 코드 0
- P2 둘, 둘 다 부하 도구의 관계 집계 범위: 예열 구간을 빼지 않음, 마지막 tick 뒤 끝난 실행이 빠짐. 관계 흐름이 cycle 과 따로 돌아 시각별 기록이 없어 생긴 한계라 P3 로 받고 후속(관계 실행 기록에 시각을 다는 것)으로 남깁니다. 제품 코드에는 영향이 없습니다
- 남은 P1·P2: 0

## 3회차 — PR #215 (lane 조립 분리·분석 출력 스키마 폴더·관계 흐름 이름 정리)

- 작성: Claude · 리뷰 CLI: Codex (`gpt-6-sol`)
- 기준: `d38d9bdd` (병합 직전 `dev`) · 대상: `6f9dd829` (PR head) · 병합: `01d1242b`
- 범위: 전체(PR base 대비). 동작을 바꾸지 않는 정리
- 지적: P1·P2 0건
- 남은 P1·P2: 0

## 4회차 — PR #216 (규칙 점검 수정)

- 작성: Claude · 리뷰 CLI: Codex (`gpt-6-sol`)
- 기준: `01d1242b` (병합 직전 `dev`) · 대상: `1243488e` (PR head) · 병합: `172612d2`
- 범위: 전체(PR base 대비). 규칙 점검(`~/heymoa-experiments/bigpicture/rules-audit-2026-10-01.md`)의 지금 고칠 것 다섯, 동작 변경 없음
- 지적: P1·P2 0건
- 남은 P1·P2: 0

## #222 이상 구조 기본 켬

- 기준: `c1d2966f` (병합 직전 `dev`) · 대상: `89643a85` (PR head)
- 범위: 전체(PR base 대비). 스위치 넷 기본 켬, 거르기 정책, 짝 대역
- 리뷰어: Codex gpt-6-sol (read-only)
- 지적: P1·P2 0건
- 확인을 맡긴 것: 명제 하나뿐인 회의에서 출력 스키마에 `const` 가 생기는 것을 운영 provider 가 받는가. 리뷰어는 호출로 검증하지 못했다. 운영 프로젝트 개념 요약 스키마가 이미 `Literal["DESCRIPTION"]`(`const`)로 strict 호출에 성공하고 있어 받는 것으로 본다
- 남은 P1·P2: 0
