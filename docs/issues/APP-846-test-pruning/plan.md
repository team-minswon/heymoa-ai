# 테스트·죽은 코드 정리

테스트가 7,624개까지 불었다. 감사 네 갈래(단위 infrastructure, 단위 나머지, 통합·pair·eval·replay·load,
benchmarks)의 판정을 사용자가 승인했고, 결정이 필요하던 셋(꺼진 candidate 출력 경로, benchmarks
candidate 장치·`grading/edges`, `tests/load`·eval `live_context/test_quality`)은 모두 지우기로 했다.
spec 없이 이 plan 을 직접 쓴다(사용자 결정).

**남기는 기준.** 깨지면 운영 장애·데이터 손상·계약 위반으로 이어지는 행동을 지키는 테스트.
**지우는 기준.** 죽은 코드를 지키는 것, 정책 yml·설정 기본값·프롬프트 문구·스키마 필드를 다시 적은 것,
관측 필드마다 하나씩 둔 것, 이름·구조 메타 검사, 같은 행동을 다른 층이 이미 지키는 것.
감사는 대부분 테스트 이름으로 판정했으므로 지우기 전에 본문을 열어 확인하고, 판정이 틀리면 남긴다.
**지우지 않는 것.** 값을 거절하는 제약(하한·상한·형식) 검사와 정책 값이 클라이언트·풀·로거에 실제로 전달·적용되는지 보는 검사는
값을 되풀이하는 것처럼 보여도 우리 규칙을 지키는 유일한 자리라 남긴다(리뷰 1~3회차에서 되살림).

```mermaid
flowchart LR
    S1[1 benchmarks 죽은 코드] --> S2[2 꺼진 candidate 경로]
    S2 --> S3[3 끝난 측정 도구·지원 코드·마커]
    S3 --> S4[4 benchmarks 테스트 정리]
    S4 --> S5[5 단위 application 등]
    S5 --> S6[6 단위 infrastructure]
    S6 --> S7[7 통합 중복]
```

benchmarks 의 candidate 장치가 제품의 `output_format` 을 읽어서 benchmarks 를 먼저 지운다. 반대로 하면 그 사이에 benchmarks 가 깨진다.

| 단계 | 내용 | 판정 |
|---|---|---|
| 1 | benchmarks `retrieval/`·`relation/`·`grading/retrieval.py`·`scripts/run_app600_*`, candidate holdout 장치와 실행기 결합부, `generate_app600_power_dataset.py`, `grading/edges`, 호출 없는 `load_prompts`·`spoken_lines_of` 삭제 | `-m "benchmark and not eval"` 통과, lint-imports |
| 2 | 실시간 `output_format` 의 `candidate` 분기와 그것만 쓰는 코드·프롬프트 `live/candidate`·테스트 삭제. `OutputFormat` 은 `changes` 하나가 되면 필드째 걷는다 | `grep '"candidate"' src/heymoa/infrastructure/agent/live` 빔, 단위 통과 |
| 3 | `tests/load` 와 `load` 마커, eval `live_context/test_quality` 와 그것만 쓰던 conftest fixture·비공개 데이터셋 로더, `tests/replay/normal_form`, `tests/e2e/support/`, `tests/paths.py` 의 안 쓰는 이름, pair conftest 의 효과 없는 `pytestmark` 삭제. eval 지원 코드(`_case_contract`·`_quality`)는 public smoke 가 함께 써서 남긴다. replay 는 DB 없는 단위라 기본 실행에 두고, summary_exchange 의 receipt 둘은 README 가 설명하는 교환 기록이라 남긴다 | collect 수 |
| 4 | benchmarks 테스트: `chat/test_samples.py` 를 케이스 루프로 묶고, 프롬프트 산출물 바이트·상수·포맷 문자열 단언 삭제, `test_prompt_origin` 은 import-linter 계약으로 옮김 | benchmark 단위 통과 |
| 5 | 단위 application·domain·presentation·scripts·evaluation·e2e 의 DROP·DUP | 단위 통과 |
| 6 | 단위 infrastructure 의 DROP·DUP. 중복은 지우기보다 한 테스트로 합치는 쪽 | 단위 통과 |
| 7 | 통합에서 단위가 같은 분기를 덮는 것 삭제 | 통합 통과 |

마지막에 검사 넷, 통합, pair, benchmark 단위를 한 번씩 돌리고 층별 전후 수를 PR 본문에 적는다.

## 하지 않는 것

- APP-769 범위: DTO 이중 검사, 공개면, 회의 분석 큐 밖 경로, `test_operation_citations`·`tools/test_spec`·
  `linear/test_summaries`·`test_step_labels`
- 계약 테스트, 회귀 재현 테스트, pair 테스트, toolCredentials 누출 방지 테스트
- 테스트를 지우려고 제품 코드 구조를 바꾸는 것
