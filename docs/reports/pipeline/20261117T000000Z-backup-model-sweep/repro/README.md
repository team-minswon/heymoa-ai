# 재현 자료

레포 밖 작업 폴더(`~/Projects/HeyMoa/model-sweep/`)에서 쓴 실험 정의와 분석 스크립트의 사본이다. 데이터(기록·카세트·잡은 입력)는 싣지 않았고 결과 버킷에 있다.

| 자리 | 무엇 |
|---|---|
| `defs/` | 실험 정의 34개. `run.sh`(옛 추정 상한) · `run-1690.sh`(PR #380 실비 상한)로 돌린다 |
| `pricing.yaml` | 후보 모델 단가. 새 모델은 최고 endpoint 가격, cache_write = 입력 × 1.25 |
| `grade-*.sh` | 채팅 채점(sol 주장 포함 · qwen4-max 등급만) |
| `offline/units_detail.py` · `render_detail.py` | 실시간 정답 대조를 단위·명제별로 펼침 |
| `offline/chat_agg.py` · `ops_metrics.py` | 채팅 등급·근거 없음 집계, 지연·실패·단가 |
| `offline/seats/` | 결정 모델 자리 실측(실시간 · 회의 뒤 · 지표 판정). `live/jev_variants.py` 가 Jev 지시문 변형 |

키는 환경 변수(`HEYMOA_EXPERIMENT_KEY`)로만 읽는다.
