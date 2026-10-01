# APP-603 피어 리뷰

## 1회차 — `e64149f9` (PR #203)

- 작성: Claude · 리뷰 CLI: Codex (`codex-cli 0.158.0`, `codex review`)
- 기준: `975c0527` (PR base `origin/dev`) · 대상: `e64149f9` (그때 PR head)
- 범위: 전체(PR base 대비)를 diff-first 로 두 갈래에 나눠 같은 대상 SHA 에서 동시 실행
  - A: `src/` 전체 — 종료 코드 0
  - B: `src/` 밖 전체(docs·benchmarks·`.env.example`·`infra/compose.pair.yml`·`tests/`) — 종료 코드 0
- 리뷰 뒤 PR head 가 `bd0144c3`(정책 yml 기본값 두 줄, 도입 후보 거르기 끔)로 움직였습니다. 이 커밋은 이 회차가 보지 않았습니다.

| # | 리뷰어 등급 | 지적 | 자리 | 대조 판정 |
|---|---|---|---|---|
| A1 | P2 local | 대체 주어 정제 정규식에 `참석자` 가 없습니다 | `src/heymoa/application/services/meeting_agenda_readings.py:41` | 맞음. 해석·종합 프롬프트(`prompts.yml:370,391`)는 넷을 금지하는데 정규식은 셋만 지웁니다 |
| A2 | P2 local | 해석 대체 결과와 `_topic` 본문 대체가 `display_text` 를 거치지 않습니다 | `meeting_agenda_readings.py:112`, `meeting_agenda_summary.py:122-124` | 일부. 경로는 실재합니다(명제 본문이 그대로 사용자 문장이 됩니다). 다만 명제 본문의 대체 주어는 plan 이 「안 하는 것」으로 실시간 lane 후속에 넘긴 원천이고, 대체 결과는 실패 경로에서만 납니다 |
| B1 | P1 blocking | plan 8단계(제품 결과 렌더러·표시 검사·전수 검토·`review.md`)가 구현되지 않았습니다 | `docs/issues/APP-603-agenda-summary/plan.md:110-112` | 사실은 맞음. 렌더러·표시 검사 코드가 없고 `benchmarks/` 변경은 경로 스위치뿐입니다. PR 본문은 전수 검토를 「불가·마지막 관문」으로 밝혔고 스위치 기본 꺼짐이라 운영 영향은 없습니다. 이 PR 에서 할지 후속으로 뗄지는 사람이 정합니다 |
| B2 | P1 blocking | `meeting` 스위치가 실험 manifest 에 남지 않습니다 | `benchmarks/settings.py:82-85`, `benchmarks/experiment/runner.py:317-` | 사실은 맞음, 등급은 과함. 미커밋 전환은 `code_dirty` 로만 드러나고 어느 값인지는 안 남습니다. 기존 `live` 스위치도 후보 바인딩 밖에서는 같은 상태입니다. 제품 영향은 없습니다 |
| B3 | P2 blocking | `summary_loss` 가 `report` 를 넘기지 않아 대체 사유가 기록에 없습니다 | `benchmarks/experiment/workflows/summary_loss.py:47-53` | 맞음. 기본 no-op 콜백이라 대체된 단위가 성한 회차처럼 채점됩니다 |
| B4 | P2 local | 벤치마크 `agenda` 행에 `AgendaSummary.dropped` 가 없습니다 | `benchmarks/experiment/workflows/meeting.py:64-68` | 맞음. 제품 관측(`observability/meeting_analysis.py:56-62`)에는 있고 벤치마크 행에만 빠졌습니다 |

남은 P1·P2: P1 2 · P2 4 (리뷰어 등급 기준, 수용·반려 판단 전)

### 1회차 처리 — 주 세션

| # | 처리 |
|---|---|
| A1 | 고침. 정규식에 `참석자` |
| A2 | 반려. 2회차가 짚었듯 원본 명제에 생성 문장용 정제를 걸면 「참석자 명단」 같은 실제 내용이 깎이고 빈 문장이면 대체 경로까지 실패합니다. 원천은 실시간 lane 후속입니다 |
| B1 | 반려. 8단계는 커밋하지 않는 실행기로 수행했고(plan 8단계 실행 기록), 렌더러 이관은 APP-781 로 넘깁니다 |
| B2 | 반려. 기존 `live` 스위치와 같은 상태이고 제품 영향이 없습니다. manifest 에 실행 스위치를 싣는 것은 스위치 전부를 같이 다룰 때 합니다 |
| B3 | 고침. `summary_loss` 도 `report` 를 넘겨 `agenda` 행을 남깁니다 |
| B4 | 고침. `agenda` 행에 `dropped` |

남은 P1·P2: 0 (반려 2건은 사유를 위에 적음)

## 2회차 — `c101a7b3` (1회차 뒤 diff, `e64149f9..c101a7b3`)

- 리뷰 CLI: Codex `codex exec` read-only · 종료 코드 0
- P2 1건: 원본 명제에 `display_text` 를 걸어 내용 훼손·빈 문장 실패 → A2 수정을 되돌려 해소
- 남은 P1·P2: 0
