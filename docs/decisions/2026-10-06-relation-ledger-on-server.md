---
date: 2026-10-06
scope: service
status: active
---

# 실시간 관계 원장은 서버 하나다

실시간 관계 흐름은 사건을 heymoa-server 관계 원장(`/internal/v1/notes/{noteId}/relation-events`)에
바로 덧붙이고, 다음 바퀴는 그 원장을 이어 읽는다(APP-922, 짝 APP-921). heymoa-ai DB 의 `relation_events`
쓰기와 `RELATION_LEDGER` 스위치는 지웠다. 옛 결정은 [2026-10-01](2026-10-01-relation-ledger-in-ai-db.md).

- **왜.** 서버가 회의 중 관계를 web 에 보이고(`RelationChanged`), 요약 주제 관계와 확정 저장이 원장을 읽는다.
  원장이 둘이면 한 회의의 관계가 갈린다.
- **쓰는 쪽은 하나.** 기존 사건 수 대조는 없다. 한 회의는 회의 담당(`RelationClaimRepository`)이 하나로 막고,
  판정 바퀴 하나가 `cycleKey` 멱등 요청 하나다. 실패한 묶음은 그대로 다시 보내지 않고 다음 바퀴가 다시 읽는다.
- **읽지 못하면 쓰지 않는다.** 원장을 못 읽은 바퀴는 판정하지 않는다.
- **표는 남긴다.** `relation_events` 는 되돌리기 여지로 남기고 쓰기만 멈췄다.

## 되돌리는 조건

서버 원장이 운영에서 실시간 관계를 감당하지 못할 때(덧붙이기 실패 지표가 계속 높거나 지연이 관계 흐름
상한을 넘을 때). 그때 서버 플래그를 끄고 진행 중 회의가 없을 때 코드를 되돌린다. 그 사이 회의의 관계는
서버 원장에만 있어, 되돌린 뒤 보이려면 서버 사건을 heymoa-ai DB 로 옮겨야 한다.
