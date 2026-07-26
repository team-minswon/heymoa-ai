# APP-150 무인 구간에서 통과시킨 게이트

| 게이트 | 내가 고른 것 | 왜 | 되돌리려면 |
|---|---|---|---|
| dep 갈림길 (ragas vs 자체 judge) | ragas + `langchain-community==0.4.0` 핀 | 핀 하나로 임포트 충돌이 풀림을 실측 (0.4.2는 vertexai 모듈 제거, 0.4.0엔 있음). 자체 구현 근거 소멸 | 핀 제거, ragas 빼고 LLM-judge 직접 구현 |
| 설계 승인 (brainstorming) | planner 설계 그대로 진행 | 이슈에 어떻게가 이미 절반 있었고 dep 실측으로 갈림길이 닫힘 | spec.md 결정 표 참고 |
| ragas API 선택 | legacy `ragas.metrics` (deprecated) | collections는 별도 AsyncOpenAI를 요구해 `build_chat_model` 재사용 불가. 이슈 의도 우선 | ragas v1.0 이관 시 collections로 |
| 이슈 task ④ (substring 정리) | 하나도 안 지움 | 6개 케이스 대조 결과 faithfulness가 대체하는 검사가 없음. 전부 다른 차원(recall·거절·날짜 정규식) | 겹치는 케이스가 생기면 그때 정리 |
| 임계값 | 0.7 / 격차 0.4 잠정 | 키가 없어 캘리브레이션 불가 | 키 있는 첫 실행에서 골든셋 분포 보고 조정 |
| `pytest -m eval` 실행 | 안 돌림 | 환경에 OPENAI_API_KEY 없음. 돌려도 전부 skip | 키 있는 환경에서 1회 실행 후 결과 기록 |
| qa-engineer 미투입 | llmops-engineer만 | 산출물 자체가 tests/eval이라 직군이 겹침 | — |
| 채점 근거를 재구성→실행 중 캡처로 전환 (1회차 P1 근본 원인 제거) | `run_chat`이 모델로 흘려보낸 근거를 실행 중 캡처, 채점은 그것만 봄. 게이트는 케이스→턴 수준 | 재구성은 주입 배선을 거울처럼 따라 적어 배선이 바뀌면 코퍼스가 조용히 오탐. 1회차 P1이 그 증상. 캡처는 정의상 안 어긋남 | 캡처 지점을 제거하고 케이스에서 재구성으로 되돌림 (권장 안 함) |
| 골든셋 채점 2종 (8회차 뒤 사람 판단) | `@pytest.mark.skip` + APP-179 | 캡처가 HTTP 대역에 있어 도구의 변환(`assemble`·truncate)을 못 따라감. 3·4·5·8회차 지적이 전부 이 한 뿌리. 필드를 넓히거나 좁히면 진자만 왕복함. 지우면 APP-179가 다시 써야 해서 남겨둠 | APP-179가 캡처를 도구 반환값으로 옮기면 skip 두 줄 삭제 |
