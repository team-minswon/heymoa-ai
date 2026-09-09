# 액션 아이템 문맥 읽기 교환

서버 `feature/app-462-action-context-read`(base `b4614a7a`, 2026-09-09 미커밋 상태)가
실제 Spring HTTP + PostgreSQL 로 내보낸 `GET …/action-context` 요청과 응답 원문입니다.
바이트 그대로 보관하며 수정하지 않습니다. 저장 사실은 합성이고 모델 생성은 없습니다.

| 파일 | SHA256 |
|---|---|
| `request.json` | `43726091d0d4836092308d870a77cdde44f5667bb0d5d9d898400625920ffd92` |
| `response.json` | `7d4e18047c1214efdda440e1d9344f061825e27c20de97bee21052ec28e9c63e` |

요청은 한도를 생략해 서버 기본값(`surroundingSegments=2`·`maxSegments=40`·`maxCharacters=20000`)이
적용됐습니다. 소비 검증은 `tests/unit/infrastructure/server/test_action_context_exchange.py` 입니다.
