# APP-1083 리뷰 회차

작성 주체는 Claude, 리뷰는 Codex CLI(`codex review`)다. 기준은 `origin/pro-59/lab-벤치마크와-프롬프트-API` @ `36f2de1e`.
통째로 지운 파일은 입력에서 이름만 적었다(diff 가 300KB 라 10분 상한을 넘을 위험).

| 회차 | 대상 | 범위 | P1 | P2 | 처리 |
|---|---|---|---|---|---|
| 1 | `95276b86` | 전체 | 0 | 2 | 둘 다 수용 |
| 2 | `d5643e72` | 전체 | 0 | 2 | 둘 다 수용, 같은 자리 두 번째라 구조를 바꿈 |
| 3 | `00bf64db` | 2회차 수정분 | 0 | 0 | 수렴 |

## 1회차

- [P2][local] 취소된 모델 호출이 `outcome=error` 로 섞이고 `error_type` 이 없다 — 수용. `observability.md` 대로 결과를 ok·error·cancelled 로 가르고 실패에 `error_type`(예외 이름)을 단다
  - 고치다 찾은 것: 스트리밍을 안 쓰는 호출은 취소돼도 LangChain 이 끝·오류 콜백을 부르지 않는다(직접 재현). 시작 때 넣은 라벨이 쌓이므로 라벨 맵에 상한을 둔다(`concurrency.md` 무제한 dict)
- [P2][local] spec 의 span 속성 요구를 빠뜨렸다 — 수용. 한 span 아래 호출이 여럿이라 속성 대신 지금 span 에 `model_call` 사건을 호출마다 남긴다. 본문은 싣지 않는다

## 2회차

- [P2][local] 백그라운드 lane 호출에는 떠 있는 span 이 없어 `model_call` 사건이 사라진다 — 수용. 사건 대신 호출마다 `model_call` span 을 직접 연다. 떠 있는 span 이 있으면 그 아래, 없으면 뿌리다
- [P2][local] `ainvoke` 가 취소되면 LangChain `agenerate` 가 오류 콜백을 부르지 않아 cancelled 를 못 세고 라벨이 남는다 — 수용. `GatewayChatOpenAI` 가 취소를 잡아 오류 콜백을 부르고 다시 올린다. 열린 호출은 `ModelCall` 하나로 모아 끝·실패·취소·포기 가운데 한 번만 닫는다

## 3회차

전체 범위는 10분 상한에 걸려 판정이 없었다(exit 124). 전체는 1·2회차가 봤으므로 2회차 수정분만 다시 넣었고,
샌드박스에서 테스트 실행이 종료 단계에서 멈춰(로컬은 16 passed, 3.9초) 실행 없이 읽기만으로 판정하게 했다. P1·P2 없음.
