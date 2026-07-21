# 32 https://github.com/mattpocock/skills 이걸 참고해서 적당히 어떤 agent가 langgraph 기반의 agent 서비스(멱등성, llmops, langfuse 기반 모니터링 필요) 할지 찾아봐 그리고 langfuse 기반 모니터링에 대한 docker 구현과 구조화도 포함시켜 tests는 단순한 backend 서비스가 아니기 때문에 golden dataset 및 정량 지표 llm as judge, 할루시네이션 같은 것들도 기본 test 에 필요할거야 이런 모든 llmops 와 langgraph 표준 구현에 대한 best practice를 찾아서 표준 골격에 대한 문서화를 더 구체화해

> 하네스 v0.8.0 · df1fc43

## 요청

https://github.com/mattpocock/skills 이걸 참고해서 적당히 어떤 agent가 langgraph 기반의 agent 서비스(멱등성, llmops, langfuse 기반 모니터링 필요) 할지 찾아봐 그리고 langfuse 기반 모니터링에 대한 docker 구현과 구조화도 포함시켜 tests는 단순한 backend 서비스가 아니기 때문에 golden dataset 및 정량 지표 llm as judge, 할루시네이션 같은 것들도 기본 test 에 필요할거야 이런 모든 llmops 와 langgraph 표준 구현에 대한 best practice를 찾아서 표준 골격에 대한 문서화를 더 구체화해

## 이 턴의 커밋

```
091d68f docs: LangGraph 구현 표준·LLMOps 스펙과 불변 규칙 3 정정
```

## 응답

큰 조사다. 네 갈래로 나눠 병렬로 돌린다 — 서로 독립이다.

앞서 "eval 도구는 넣지 않는다"로 결정했던 걸 뒤집는 요청이니, 근거를 제대로 모아서 문서에 남기겠다.

조사 결과 중 **하나가 우리 불변 규칙을 깨뜨린다.** 계약 문서에도 박혀 있는 규칙이라 직접 재현해서 확인한다.

확인됐다. **`configurable`에 문자열로 넣은 토큰이 checkpoint metadata에 그대로 남는다.** 대안이 진짜 안전한지도 검증한다.

둘 다 검증했다. **`context=`는 깨끗하고 `configurable`은 샌다.**

계약 문서에도 박힌 규칙이 틀린 것이라 별도 스펙으로 남긴다 — 기반 설계 문서에 욱여넣으면 500줄이 넘는다.

불변 규칙 3번을 고친다 — 틀린 내용이고, 금지형 대신 positive로 다시 쓴다:

기반 설계 문서의 "eval 넣지 않는다" 결정도 뒤집혔으니 정정한다:
