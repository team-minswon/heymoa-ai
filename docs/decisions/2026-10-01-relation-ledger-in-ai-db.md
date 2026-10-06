---
date: 2026-10-01
scope: service
status: superseded
---

# 실시간 관계 원장은 heymoa-ai DB 의 작업 원장이고, 최종 관계는 회의 뒤 분석 본문으로 간다

> APP-922 가 원장을 서버 하나로 바꿨다. `RELATION_LEDGER` 스위치와 DB 쓰기 경로는 지웠고 `relation_events`
> 표는 되돌리기 여지로 남겼다(spec APP-922 §4).

실시간 관계 흐름의 사건 이력은 heymoa-ai DB 의 `relation_events` 에 쓴다(APP-775). 이 원장은 AI 가 cycle
사이에 관계 상태를 이어 가려고 쥐는 작업 원장이다. 최종 관계는 회의 뒤 분석의 RELATIONS callback 본문으로
서버에 전달하고, 서버는 그 본문을 이미 저장한다. 사용자 결정이다(2026-10-01).

- **PRO-48 D11(간선 원장은 서버 소유)과의 관계.** 최종 결과가 서버 본문에 저장되는 것으로 D11 을 충족한다.
  회의 중의 중간 사건까지 서버가 가질 이유가 지금은 없다.
- **왜 서버 API 를 기다리지 않나.** 서버 관계 사건 API(`/internal/v1/notes/{id}/relation-events`)는
  시제품(heymoa-server `5031a4b0`)에만 있고 정식 구현(APP-737)은 아직이다. 그것 없이 실시간 관계를 켤 수 없었다.
- **모양.** 칸 이름과 사건 내용 키는 서버 시제품과 wire(`RelationEventBody`)를 따른다. 덧붙이기는 길이를
  세어 읽은 길이와 다르면 `RelationLedgerConflictError`(서버 409 와 같은 뜻)다. 같은 순번을 동시에 쓰면 기본 키
  `(note_id, seq)` 가 늦은 쪽을 막고 같은 오류가 된다(APP-862 에서 advisory lock 을 지움).
- **회의 뒤 분석이 읽는 자리.** port 의 `RelationLedger.load_relation_states` 가 사건을 접은 회의별 현재 상태를
  준다. RELATIONS 생성에 잇는 일은 따로 한다.
- 서버 구현(`HttpRelationLedger`)은 지우지 않고, `RELATION_LEDGER=server` 로 바꿔 끼운다. 기본은 `database`.
- 지운 회의의 행은 `PgDeletedNotes` 가 다른 실시간 표와 함께 지운다.

## 되돌리는 조건

서버가 회의 중 관계를 실시간으로 보여 줘야 할 때(웹 실시간 표시). 그때 APP-737 을 배포하고
`RELATION_LEDGER=server` 로 바꾼다. 진행 중인 회의의 DB 원장 사건은 서버로 옮기지 않으면 이력 길이가 어긋나
그 회의의 덧붙이기가 계속 충돌하므로, 전환은 진행 중인 회의가 없을 때 하거나 옮기는 도구를 그때 만든다.
