# 실시간 안건 회의 끝 처리 통일 — 구현 순서

- 이슈: [APP-1387](https://linear.app/minswon/issue/APP-1387)
- spec: docs `docs/app-1387/live-agenda-unify:projects/PRO-48-명제-관계-온톨로지-재정립/spec/APP-1387/spec.md` @ `74e9d3a`
- 프로젝트 브랜치: 없음. PRO-48 브랜치(`pro-48/명제-관계-온톨로지-재정립`)는 dev 보다 19커밋 뒤처졌고, 같은 프로젝트의 APP-1322·APP-1358 도 dev 로 바로 올렸다. 부모 없는 이슈는 dev 로 간다(CLAUDE.md)
- APP 브랜치: `feat/app-1387/live-agenda-unify` ← `dev`
- 병합: APP → `dev` PR squash. 검사 넷과 21회의 측정 보고 뒤
- 검증: `uv run ruff check . && uv run mypy && uv run lint-imports --cache-dir .cache/import-linter && uv run pytest`

## spec 검토 결과

| 관점 | 물은 것 | 답 |
|---|---|---|
| 계약 | 우리가 발행한 약속과 어긋나나 | 안 어긋난다. 끝난 노트의 안건 쓰기는 지금도 `HttpNoteAgendas.save_agendas` → `PUT /internal/v1/notes/{noteId}/agendas`(APP-1116)이고, 회의 끝 호출이 평소 `settle` 로 바뀌어도 같은 경로·같은 `NoteAgendasDto` 를 쓴다. callback `SUMMARY` 는 회의 뒤 분석이 쓰며 이 이슈가 건드리지 않는다 |
| 실측 | 근거로 댄 숫자가 실제로 잰 것인가 | 정확도 표는 exp/live-link 커밋 `6e34788d3` 메시지와 안건 트랙 기록에서 왔다. 21회의·판정자 둘·천장 대비이고 회차 흔들림은 회의 끝 판에 대해 재지 않았다. 바뀐 뒤 정확도(84~86%)는 회의 중 판에서 옮긴 짐작이라 5단계에서 잰다 |
| 경계 | 영향받는 호출자·마이그레이션·테스트 더블을 모두 확인했나 | 호출자: `settle_closing` 은 `AgendaLinkSteps._settle_closing` 하나, `closing_settler` 는 `live_lanes.py` 조립 하나, `AgendaSettlePolicy.closing` 은 조립과 `_require_lease_beyond_settle`, `SettleRequestDto.transcript` 는 `settle_closing` 과 `model_io._transcript`·`_proposals`. 지시문 이름은 `agendas.yml` 의 `live`·`closing`·`final` 셋. 마이그레이션 없음. 테스트: `test_live_settlement`·`test_agenda_steps`·`test_link_service`·`test_settler`·`test_policies`·통합 `test_live_link_threads`. 지시문 등록은 배포의 `scripts.activate_prompts` 가 이 커밋의 `prompts.yml` 을 올리므로 따로 할 일이 없다. 지표 `call_site="live-agenda-close"` 가 사라진다 |
| 되돌리기 | 복구 비용은 얼마인가 | squash 한 커밋 revert. DB·계약 변화가 없고, 배포 때 지운 지시문은 revert 하면 다시 등록된다 |
| 사람에게 물은 것 | spec 의 열린 질문에 답이 났나 | ① `as_of_sequence`: 코드로 답했다. 끝난 회의의 마지막 묶음은 종료 경계까지 가므로(`next_watermark`) 남은 묶음이 있으면 끝 호출의 `watermark_sequence` 가 회의 끝이다. 남은 묶음이 없으면 직전 확정이 이미 그 워터마크다. 회의 뒤 분석의 기준은 마지막 발화 sequence(`meeting_agendas.py` 의 `end`)라, 경계 뒤 발화가 없으면 덮는다. 2단계 테스트로 고정한다. ② 띠 변화량의 척도: 아직 안 났다. 5단계 측정 전에 사용자에게 묻는다 |

## 건드리는 것

| 파일 | 지금 무엇인가 | 무엇으로 바뀌나 |
|---|---|---|
| `src/heymoa/infrastructure/policies/prompts.yml` | `agenda/settle`(주제 정의)·`live/agenda_close`(결과 정의, 전사) | `live/agenda` 하나. 본문은 [`docs/prompt.md`](docs/prompt.md) 그대로 |
| `src/heymoa/infrastructure/policies/agendas.yml` | `live`·`final` 이 `agenda/settle`, `closing` 절 | `live`·`final` 이 `live/agenda`, `closing` 절 삭제 |
| `src/heymoa/application/policies/agendas.py` | `closing: MeetingCall`, 점유 기한 검사가 `closing` 을 봄 | `closing` 필드 삭제, 검사는 `live`·`relation` 만 |
| `src/heymoa/application/dto/agendas.py` | `is_agenda_due` 가 `ended` 면 늘 참, `SettleRequestDto.transcript` | 관계와 같은 `_is_due` 만, `transcript` 칸 삭제 |
| `src/heymoa/application/services/agendas/live_settlement.py` | `settle` · `settle_closing` · `closing_settler` | `settle` 만. `build_fresh_request`·`replace`·`_texts` 쓰임이 줄면 함께 정리 |
| `src/heymoa/application/services/live_link/agenda_link.py` | `settle` 이 `ended` 면 `_settle_closing`(실패 전부 소비) | 분기 삭제. 끝난 회의도 평소 실패 처리 |
| `src/heymoa/infrastructure/agent/agendas/model_io.py` | `_transcript`, 전사 유무로 근거 발화를 붙일지 가름 | `_transcript` 삭제, 근거 발화는 늘 붙임 |
| `src/heymoa/infrastructure/container/live_lanes.py` | `LangChainAgendaSettler` 둘(`live-agenda`·`live-agenda-close`) | 하나 |
| `src/heymoa/application/services/agendas/inputs.py` | 문턱 미만이면 `build_fresh_request`(앞선 안건 없음), 이상이면 `build_incremental_request`(대표 명제) | 문턱 미만이면 명제 전부 + 앞선 안건·소속, 이상이면 대표 명제. 앞선 안건이 없으면 둘 다 명제 전부로 처음 정하는 것과 같다. `build_fresh_request` 는 쓰는 곳이 없어져 지운다 |
| `src/heymoa/application/policies/agendas.py` · `agendas.yml` | `fresh_until_proposals` — 「이보다 적으면 새로 확정」 | `full_until_proposals` — 「이보다 적으면 명제를 전부 싣는다」. 값은 그대로 |
| `docs/design/live-lane.md` | 「회의 끝」 항목이 전사 전체 새 확정을 설명 | 관계와 같은 남은 묶음 규칙으로 |
| 테스트 6파일 | 회의 끝 새 확정·전사 렌더·`closing` 정책을 고정 | 회의 끝 경로 테스트를 「남은 묶음이 있으면 평소 걸음, 없으면 호출 없음」으로 교체 |

`TranscriptTexts` 는 관계 걸음과 명제 적재(`load_live_proposals`)도 쓰므로 남는다. 지울지는 `live_settlement.py` 의 남은 쓰임으로 판단한다.

## 순서

```mermaid
flowchart LR
    A[1. 지시문 통일] --> B[2. 회의 끝 걸음 통일]
    B --> B2[3. 짧은 회의도 앞선 안건에서]
    B2 --> C[4. 문서 갱신]
    C --> D[5. 21회의 측정]
    D --> E[마지막 관문 → PR]
```

### 1. 지시문 `live/agenda` 하나로 통일

- 바꾸는 것: `prompts.yml` 에 `live/agenda` 를 넣고 `agenda/settle` 을 지운다. `agendas.yml` 의 `live`·`final` 을 `live/agenda` 로. `live/agenda_close` 는 2단계에서 `closing` 과 함께 지운다
- 검증: `uv run pytest tests/unit/infrastructure/config tests/unit/infrastructure/agent/agendas -q`
- 되돌리기: 이 커밋 revert

### 2. 회의 끝 걸음을 관계와 같게

- 바꾸는 것: `is_agenda_due` 의 `ended or` 삭제, `AgendaLinkSteps` 의 끝난 회의 분기 삭제, `settle_closing`·`closing_settler`·`AgendaSettlePolicy.closing`·`agendas.yml` `closing` 절·`live/agenda_close`·`SettleRequestDto.transcript`·`_transcript` 삭제, 조립에서 settler 하나로. 테스트를 고친다 — 끝난 회의에 남은 묶음이 없으면 안건 thread 가 돌지 않음, 있으면 `live/agenda` 로 한 번 돎, 끝 호출의 `as_of_sequence` 가 종료 경계와 같음
- 검증: `uv run pytest tests/unit/application/agendas tests/unit/application/live_link tests/unit/infrastructure -q && uv run mypy && uv run lint-imports --cache-dir .cache/import-linter`, 그다음 `uv run pytest tests/integration/test_live_link_threads.py -q`
- 되돌리기: 이 커밋 revert. 1단계와 독립이다

### 3. 명제가 적은 회의도 앞선 안건에서 잇기

- 바꾸는 것: `build_settle_request` 의 문턱 분기, 정책 필드 이름(`fresh_until_proposals` → `full_until_proposals`)과 `agendas.yml`·`agent-graphs.md` 의 같은 이름, `build_fresh_request` 삭제. 테스트 — 문턱 미만에서 앞선 안건·소속이 실리고 명제는 전부 실림, 앞선 안건이 없으면 소속 없이 전부 실림
- 검증: `uv run pytest tests/unit/application/agendas tests/unit/infrastructure/agent/meeting_analysis -q && uv run mypy`
- 되돌리기: 이 커밋 revert. 2단계와 독립이다

### 4. 설계 문서 갱신

- 바꾸는 것: `docs/design/live-lane.md` 「회의 끝」 항목. 그라파나 「실시간 lane — 호출별」 패널이 `live-agenda-close` 를 따로 그리면 그 칸이 비게 된다는 것을 PR 본문 배포 항목에 적는다(패널은 운영에서 고친다)
- 검증: `grep -rn "agenda_close\|agenda/settle\|settle_closing" src docs/design` 이 비어야 한다
- 되돌리기: 이 커밋 revert

### 5. 21회의 운영 동등 측정

- 바꾸는 것: 코드 없음. exp/live-link 의 안건 트랙 도구로 회의 중 확정을 끝까지 돌리고, 마지막 결과를 정답 `reference_d11` 과 대조한다. 비교는 지금 운영(회의 끝 `live/agenda_close` 87·89%)
- 먼저: 띠 변화량 척도를 사용자에게 묻고, 유료 실행 승인을 받는다
- 검증: 회의별 정확도·안건 수와, 회의 끝 직전 대비 최종 띠 변화량을 보고한다. 문턱 미만 14회의와 이상 7회의를 나눠 본다 — 문턱 미만에서 초반 쪼갬이 굳는지가 3단계의 위험이다. 원출력에서 실패 사례 셋을 직접 읽는다
- 되돌리기: 해당 없음

## 마지막 관문

2~4단계가 끝나고 5단계 보고 전에 `uv run ruff check . && uv run ruff format --check . && uv run mypy && uv run lint-imports --cache-dir .cache/import-linter && uv run pytest` 를 한 번 통째로 돈다. PR 은 5단계 결과를 본문에 싣고 연다. 이 레포는 PR CI 가 같은 검사를 다시 돈다.

## 안 하는 것

- 구간 출력(`segments`)과 문턱 값 조정 — spec 범위 밖
- 그라파나 패널 수정 — 운영 대시보드라 코드 밖. PR 본문 배포 항목으로 넘긴다
- 회의 뒤 분석의 `handoff_wait_seconds`·`final` 시한·추론 강도

## dev 를 다시 합치며 달라진 것

- 리팩토링(APP-1632)으로 조립은 `infrastructure/runtime/lanes/live.py`, 지시문은 `policies/prompts/{ko,en}/` 로 옮겨졌다. 1~4단계를 그 자리에 다시 넣었다
- 그사이 영어 지시문이 생겼다. `en/live.yml` 에도 `live/agenda` 를 같은 절차로 새로 썼다. 정의 절은 영어 `live/agenda_close` 의 문장을 그대로 옮겼다. 영어 문안은 측정하지 않았다
- 쓰는 곳이 없어진 문구 `agenda/transcript` 를 지웠다
- 남은 것은 5단계(21회의 유료 측정)와 PR 이다
