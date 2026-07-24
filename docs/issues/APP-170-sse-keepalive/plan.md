# APP-170 — 채팅 SSE keepalive comment 발행

이슈가 "어떻게"까지 정해 줬다(자리·형식·간격·테스트). spec은 따로 쓰지 않고 계약 절을 원본으로 삼는다.
계약: `git -C ../docs show origin/main:contracts/asyncapi-server-ai.yml` keepalive 절.

## 무엇이 바뀌나

```mermaid
sequenceDiagram
    participant S as heymoa-server
    participant F as `_frames` (변경 지점)
    participant G as 채팅 스트림 (승인 대기 중)
    S->>F: SSE 읽기
    F->>G: 다음 이벤트 대기 (asyncio.wait, timeout=15s)
    rect rgb(230, 245, 230)
        Note over F: 15초 안에 이벤트 없음
        F-->>S: ": keepalive\n\n" (comment, 이벤트 아님)
        F->>G: 같은 대기 계속 (태스크 취소 없음)
    end
    G-->>F: 이벤트 도착
    F-->>S: "event: ...\ndata: ...\n\n"
```

## 작업 순서

1. `_frames`에 keepalive 삽입 + 상수 `KEEPALIVE_INTERVAL_SECONDS = 15.0`(계약 출처 주석 한 줄)
2. 테스트: 승인 대기가 keepalive 간격을 넘겨도 comment가 흐르고 스트림이 안 끊긴다.
   실제 60초를 기다리지 않고 간격을 monkeypatch로 줄여 같은 비율(대기 > 간격)을 검증한다
3. 검사 4종 × pytest 2회 → 아티팩트 → PR → codex 리뷰

## 함정 (확인함)

- **`asyncio.wait_for(anext(it), 15)`는 못 쓴다.** 타임아웃이 pending `__anext__` 태스크를
  취소하고, 그 CancelledError가 소스 제너레이터(승인 interrupt 대기 중)로 전파돼 턴이 죽는다.
  `asyncio.wait({task}, timeout=...)`은 타임아웃에 태스크를 취소하지 않는다 — 이걸 쓴다
- keepalive는 `event:` 줄 없이 `:`로 시작해야 server 행 파서가 무시한다 (계약 34행)
- 클라이언트가 끊어 `_frames`가 닫히면 pending 태스크를 정리(cancel)해야 태스크 누수가 없다
