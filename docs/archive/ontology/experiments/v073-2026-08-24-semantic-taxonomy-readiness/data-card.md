# v073 Dataset Card

상태: **AI 단일판정 silver 유형표 구축 완료 — 균형 실험 quota 미충족**

- 출발 모집단: `datasets/meetings-sessions-88`
- 자연 단위: session
- 배포 장르: 비식별 한국어 업무 회의
- 필요한 유형: brainstorming, negotiation, retrospective, interview, planning/status,
  operations/incident
- 제외되지 않고 보이는 유형: mixed, unknown
- private 원문 위치: `work/annotation/v073/` 아래 ignored packet
- tracked 항목: session ID, segment/text 길이, AI silver 유형 판정, hash, aggregate count만

`session-types.tsv`는 2026-08-24에 AI 단일판정으로 채웠다. 이 판은 `[silver/ours]`이며
사람 판정, human gold, human-human IAA가 아니다. 전체 목적과 업무회의 적합성을 기준으로
35세션만 포함했다. 포함 분포는 brainstorming 12, interview 12, planning/status 9,
retrospective 2, negotiation 0, operations/incident 0이다. 따라서 현재 판만으로는 각 core
type에서 calibration 2세션과 locked 10세션을 뽑을 수 없다. 부족한 유형은 공개 데이터로
대체하지 않고, 별도 승인·비식별 처리를 거친 내부 회의를 추가 수집한다.

유형 라벨의 provenance와 제외 규칙은 `session-type-label-card.md`가 정본이다.

승인 receipt에는 정확한 dataset SHA-256과 승인 시각이 있어야 한다. receipt가 없거나 hash가
다르면 Batch 제출 preflight가 실패한다.
