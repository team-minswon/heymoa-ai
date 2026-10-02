# 채팅 입장 12 · 연결 몫 상한 제거 · 분석 SQS 소비를 라이브러리로

10-02 정각 피크 시험의 결론을 코드에 옮긴다. 채팅은 CPU 가 벽이라 입장 상한을 12 로 낮추고,
분석·실시간의 기능별 연결 몫 상한은 걷는다(풀은 하나, 동시 수는 소비자 일꾼 수와 실시간 `max_concurrency` 가 정한다).

| 단계 | 내용 | 판정 |
|---|---|---|
| 1 | `chat_admission.max_running_turns` 40→12, 기본값 16→12. 넘으면 0.3초 대기 뒤 429 `CAPACITY`(기존 동작) | 정책 테스트 |
| 2 | `LimitedSingleFlight`·`AnalysisSlots`·`build_analysis_running`·`_CONNECTIONS_PER_RUN`·실시간 몫 상한·네 몫 정책 제거. 풀은 `pool_size`/`max_overflow` 직접 설정, 예산 검증·checkpoint 풀·락·실시간 `max_concurrency` 유지 | 기동 검증·기존 테스트 정리 |
| 3 | 분석 SQS 소비를 aioboto3 + 큐별 고정 일꾼 2개로. 성공 때만 삭제, 실패 재전달, 가시성 연장, 90초 drain 유지 | 일꾼 수·소비자 동작 테스트 |

## 하지 않는 것

- 채팅 Valkey 락·분석 임대·실시간 시도 행(락 교체)은 건드리지 않는다
- 배포는 팀원의 APP-605 가 운영에 안 나간 채 dev 에 섞여 있어 별도 결정을 받는다
