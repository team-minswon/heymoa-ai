---
date: 2026-11-16
scope: service
status: active
---

# 수명은 단계 목록이, 조립은 lane 과 등록기가 갖는다

기동과 종료는 순서 있는 단계 목록을 `AsyncExitStack` 에 쌓아 연 역순으로 닫는다(APP-1635).
서비스 조립은 lane 하나에 파일 하나(`container/lanes/`)가 하고, 실행기는 lane 목록을 돌기만 한다(APP-1636).
DAO 같은 컴포넌트는 `Injected[T]` 로 의존을 받고, `RegistryBuilder.build()` 가 기동 때
등록 누락 · 중복 · 순환을 검사한 뒤 꺼내기만 되는 `Registry` 를 낸다(APP-1655).

```mermaid
stateDiagram-v2
    [*] --> 단계목록: 수명 = AsyncExitStack
    단계목록 --> lane: 조립 = Lane.build
    lane --> Registry: 컴포넌트 = Injected[T]
    Registry --> DI라이브러리: 요청 scope 가 필요해짐
```

## 근거

- 수명이 필요한 것은 앱 하나 · 연결 몇 개뿐이다. 요청마다 새로 만드는 것은 DB 세션 하나이고
  어댑터 메서드가 열고 닫는다. 범위 수명을 위한 컨테이너 계층은 지금 할 일이 없다
- 오픈소스 비교(Dify · OpenHands · LiteLLM · Open WebUI · Langflow)에서도 수명은 lifespan 과
  exit stack 이 쥐고, 지연 생성하는 자작 DI 는 등록 누락을 첫 요청까지 숨겼다. 그래서 검사를 `build()` 에 둔다
- `Registry.get(T, **given)` 처럼 인자에 따라 싱글턴 여부가 갈리면 같은 호출의 뜻이 둘이다.
  싱글턴은 `get`, 정책 값을 받아 새로 만드는 것은 `create` 로 나눴다

[2026-10-03 ADR](2026-10-03-sync-db-gateway.md) 의 "요청 · 범위 수명이 필요하면 DI 라이브러리" 조건을
이 문서가 **요청 scope 가 필요해질 때**로 좁힌다.

## 되돌리는 조건

- 요청 · 세션 scope 의 객체가 둘 이상 생겨 어댑터가 직접 열고 닫기 어려워지면 DI 라이브러리로 올린다
- `build()` 의 전역 검사가 lane 일부 적재(APP-1657)와 부딪혀 거짓 실패를 내면, 검사 대상을 켜진 lane 의
  컴포넌트로 좁힌다
