# 연구 보고서

`exp/*` 브랜치에서 `python -m benchmarks publish` 로 발행한 보고서가 lane 마다
`<lane>/<시작 시각 UTC>-<실험>/` 로 쌓인다. 발행한 뒤에는 고치지 않는다. 발행과 착륙 절차는
[design/experiments.md](../design/experiments.md#연구-보고서-발행) 에 있다.

## 최종보고서 벤치마크 종합 (2026-11-12)

APP-1501 최종보고서 벤치마크(11-02 ~ 11-10)의 결과를 영역별로 모은 종합 보고서다. `publish` 가 낸 실행별 보고서와 달리 손으로 썼고, 「결과」 절의 수치는 실행 폴더의 원자료에서 다시 계산했다. 영역 보고서 넷(실시간 분류 · 회의 뒤 요약 · 회의 간 연결 · 채팅)은 시스템 구성(모델 · 그래프 · 리트리버 · 도구), 실험 설계와 실험한 지시문, 결과, 지시문 수정 이력, 기각 · 반려한 것, 한계, 재현 방법을 같은 순서로 싣는다. 운영 보고서와 개발 경과 보고서는 성격이 달라 절 구성이 다르다.

| 영역 | 보고서 | 핵심 수치 |
|---|---|---|
| 실시간 분류 | [live/20261112T040000Z-final-report-live](live/20261112T040000Z-final-report-live/report.md) | 틀린 명제 6.37% (9월) → 2.26% (회의 32개 중 29개에서 감소). 측정 회의는 운영 64개 + 공개 327개 |
| 회의 뒤 요약 | [meeting_summary/20261112T040000Z-final-report-summary](meeting_summary/20261112T040000Z-final-report-summary/report.md) | 등급 4.15~4.61. 안건별 요약 4.4~4.8, 회의 정리 3.2~3.8 |
| 회의 간 연결 · 연결 지도 | [meeting_links/20261112T040000Z-final-report-links](meeting_links/20261112T040000Z-final-report-links/report.md) | 엉뚱한 연결 9.8% → 2.6%. 판정 등급 틀림은 37~42% |
| 채팅 에이전트 | [chat/20261112T040000Z-final-report-chat](chat/20261112T040000Z-final-report-chat/report.md) | 보류 셋 등급 4.67 → 4.83 (18승 4패). 근거 없는 주장 3.85% |
| 전체 파이프라인 · 운영 효율 | [pipeline/20261112T040000Z-final-report-operations](pipeline/20261112T040000Z-final-report-operations/report.md) | 회의 8개 전 단계 성공. 재생 지연 p95 10.5~16.7초. 운영 체감 지연 p95 는 33초로 10월과 같다 |
| 개발 경과 | [pipeline/20261112T040000Z-final-report-history](pipeline/20261112T040000Z-final-report-history/report.md) | 검색(RRF) · 지시문 버전 관리 · 실험 체계의 변천. 구조 변경 이력([structure.md](pipeline/20261112T040000Z-final-report-history/structure.md): 실시간 · 회의 뒤 분석 · 채팅 · 모델과 배치, 줄기별 개선 방향). 조사 원본 부록 셋 |

개발 경과 보고서, 각 보고서의 「지시문 수정 이력」 절, 운영 보고서의 「운영 지표」 절의 수치는 커밋 본문과 문서에 적힌 값을 옮긴 것이고 이번에 다시 재지 않았다.

## 예비 모델 비교 (2026-11-21)

운영 luna 를 대신하거나 거들 LLM 과 OpenRouter 결정 모델을 lane 마다 견준 종합이다. 손으로 썼고 수치는 실행 폴더 원자료에서 다시 계산했다: [pipeline/20261117T000000Z-backup-model-sweep](pipeline/20261117T000000Z-backup-model-sweep/report.md). 요약은 luna 유지(luna-pro 와 같은 급), 실시간은 예비 없음, 채팅 예비는 첫 글자가 빠른 gemini-3.8-flash 가 먼저(luna-pro 는 같은 급이나 느림), 결정 모델은 실시간 관계 · 회의 간 연결 검증 · 채팅 근거 없는 주장 판정에 들어갈 수 있다. Jev 거름은 실시간 벤치마크가 판정자를 조립하지 않아 재생으로는 못 쟀고, 따로 잰 지시문 변형은 보고서에 있다.

## 읽을 때 알아둘 것 (2026-11-20)

발행한 보고서는 고치지 않으므로 정정은 여기에 둔다.

- **채팅 c1**: 채팅 보고서의 「채택했다」는 보류 셋 4회차 결과다. 전체 201건 재측정에서는 재현되지 않았고(31승 25패, p=0.504), 그래서 효과를 확인한 것이 아니라 해롭다는 근거가 없어 둔 것이다. 결정은 [ADR](../decisions/2026-11-20-chat-relation-kinds-kept-unreproduced.md)에 있다
- **운영 보고서의 「비어 있는 칸」**: 요약의 결정 목록과 안건의 결론·설명·미결 칸은 APP-604에서 새 결과의 옛 칸을 비우기로 한 것이라 결함이 아니다. 같은 절의 프로젝트 관계 0건은 AMI 회의가 프로젝트에 속하지 않아서 나온 예상값이다. 기한 0/14와 닫힌 명제 0은 원인을 가리지 않았다
