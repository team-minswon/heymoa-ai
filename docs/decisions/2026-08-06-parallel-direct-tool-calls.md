---
date: 2026-08-06
scope: service
status: active
---

# 오케스트레이터는 도구를 한 번에 여러 개 부른다

APP-365에서 `orchestrator/model.py`의 `bind_tools(..., parallel_tool_calls=False)`를
`True`로 바꿨다. **provider 서브그래프(`providers/nodes/model.py`)는 `False` 그대로다.**

## 왜

**느린 채팅 턴을 먹는 것은 도구가 아니라 왕복마다 붙는 모델 호출이다.** Langfuse의
`tool_roundtrips >= 2`인 채팅 trace 43건을 전수로 봤다 (`scripts/analyze_tool_loops.py`).

| 층 | 총 소요 중 |
|---|---|
| 도구 실행 | 0~3% (0.0~3.2초) |
| 모델 호출 | 72~99% |

43건 중 42건이 「모델 호출 느림」으로 분류됐고, 모델 호출 수를 도구 수로 나눈 값의
중앙값이 1.88이다. 도구 하나에 모델 호출이 하나가 아니라 둘 가까이 붙는다.

**병렬로 묶일 자리가 실재한다.** `notes_read`를 서로 다른 note_id로 네 번 이어 부른
턴(34.6초, 모델 호출 5회 중 33.6초)이 있다. 넷은 서로를 안 기다린다. 한 번에 부르면
왕복 넷이 하나가 된다.

**provider 쪽을 같이 켜지 않는 이유는 승인이다.** 승인 게이트가 도구 호출 하나 단위라,
병렬이 들어오면 `approval` 노드가 여러 `interrupt`를 어떻게 다룰지가 새 설계가 된다.

## 무엇을 잃을 수 있나

`orchestrator/routing.route()`는 **한 갈래가 전부를 맡을 때만** 그리로 보내고, 섞이면
통째로 거절 갈래로 간다. 병렬을 켜면 `transcripts_search`와 `handoff_linear`가 한 번에
나올 수 있고, 그러면 거절 왕복이 하나 더 붙는다. 줄이려던 것을 늘린다.

쪼개서 보내지는 않는다. 한 갈래가 답하지 않은 `tool_call`이 남으면 다음 모델 호출이
400으로 죽는다.

**병렬은 호출별 실패 격리를 전제로 한다.** 격리가 없으면 호출 하나가 올린 예외가 같이
부른 형제 호출의 결과까지 버리고 턴을 죽인다. 그러면 이 결정은 이득이 아니라 손실이다.
`branches/direct_tools.py`가 바깥이 낸 실패(`DomainError`)를 그 호출에만 `error`로
답하고, 같은 조회의 지문을 실행 전에 예약해서 형제 호출이 같은 것을 두 번 돌지 않게 한다.
받아들인 손실이 하나 있다 — 한 메시지 안에서 첫 호출이 실패하면 같은 인자의 형제 호출은
그 왕복에서 재시도하지 못하고 다음 왕복으로 밀린다.

## 이득을 어디서 보나

`tool_batches`다. 도구를 부른 모델 응답의 수이고, 로그와 trace 점수에 같이 나간다.
`tools`(=점수 `tool_roundtrips`)는 호출 수라 병렬로 묶어도 안 줄어든다. 노트 넷을 읽는
턴은 병렬 전이 `tools=4 tool_batches=4`, 병렬 뒤가 `tools=4 tool_batches=1`이다.
이 결정의 효과를 그 둘의 차로 본다.

## 되돌리는 조건

하나라도 걸리면 `parallel_tool_calls=False`로 되돌린다.

| 신호 | 어디서 보나 |
|---|---|
| eval의 `tool_choice`·`tools_finished`가 새로 깨진다 | `pytest -m "eval and not integration and not e2e" tests/evaluation/chatbot/test_quality.py` |
| 거절 갈래 진입이 전체 턴의 5%를 넘는다 | `실행 지표` 로그의 `refusals`. 이 값은 이 결정과 같이 들어갔다 |
| `mention_coverage` 중앙값이 떨어진다 | eval 리포트 |

되돌릴 때 거절 계측(`refusals`)은 남긴다. 섞인 호출을 쪼개 보내는 설계를 나중에 볼 때
같은 값을 다시 재야 한다.

## 아직 안 한 것

**이 결정은 eval로 검증되지 않았다.** 구현 세션이 과금되는 실행을 못 돌린다. 병합 전에
사람이 위 표의 첫 줄과 셋째 줄을 한 번씩 돌려야 한다. 그 전까지 이 결정은
**근거는 실측이고 검증은 미완**이다.
