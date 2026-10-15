# APP-1083 리뷰 회차

작성 주체는 Claude, 리뷰는 Codex CLI(`codex review`)다. 기준은 `origin/pro-59/lab-벤치마크와-프롬프트-API` @ `36f2de1e`.
통째로 지운 파일은 입력에서 이름만 적었다(diff 가 300KB 라 10분 상한을 넘을 위험).

| 회차 | 대상 | 범위 | P1 | P2 | 처리 |
|---|---|---|---|---|---|
| 1 | `95276b86` | 전체 | 0 | 2 | 둘 다 수용 |

## 1회차

- [P2][local] 취소된 모델 호출이 `outcome=error` 로 섞이고 `error_type` 이 없다 — 수용. `observability.md` 대로 결과를 ok·error·cancelled 로 가르고 실패에 `error_type`(예외 이름)을 단다
  - 고치다 찾은 것: 스트리밍을 안 쓰는 호출은 취소돼도 LangChain 이 끝·오류 콜백을 부르지 않는다(직접 재현). 시작 때 넣은 라벨이 쌓이므로 라벨 맵에 상한을 둔다(`concurrency.md` 무제한 dict)
- [P2][local] spec 의 span 속성 요구를 빠뜨렸다 — 수용. 한 span 아래 호출이 여럿이라 속성 대신 지금 span 에 `model_call` 사건을 호출마다 남긴다. 본문은 싣지 않는다
