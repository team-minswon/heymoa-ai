# v073 Session Type Label Card

- 대상: `datasets/meetings-sessions-88`
- dataset SHA-256: `ea75f33e8fc6194b1f2498f60272425cd1094ab74327d01d6c2a7a9ac0a1a8b9`
- 판정일: 2026-08-24
- tier/source: `[silver/ours]`
- evidence: AI 단일판정
- human gold: false
- 산출물: `session-types.tsv`

## 판정 규칙

세션 전체의 주목적을 brainstorming, negotiation, retrospective, interview,
planning/status, operations/incident 중 하나로 판정했다. 목적이 복합적이면 `MIXED`, 맥락이
부족하거나 업무회의가 아니면 `UNKNOWN`으로 남겼다. 강의·실습, 기기·전사 테스트, 노래,
지나치게 짧은 녹음은 core quota에서 제외했다. 명확한 core 유형이어도 전사 정보량이 부족하면
`included=false`로 두었다. quota를 맞추기 위한 유형 강제 배정은 하지 않았다.

`rationale`의 `AI_SILVER:` 접두사는 이 라벨이 사람 판정이 아님을 행 단위로 보존한다.
원문이나 직접 인용은 tracked 파일에 기록하지 않았다.

## 결과

| primary type | 전체 | 포함 |
|---|---:|---:|
| BRAINSTORMING | 13 | 12 |
| NEGOTIATION | 0 | 0 |
| RETROSPECTIVE | 2 | 2 |
| INTERVIEW | 12 | 12 |
| PLANNING_STATUS | 9 | 9 |
| OPS_INCIDENT | 0 | 0 |
| MIXED | 3 | 0 |
| UNKNOWN | 49 | 0 |
| 합계 | 88 | 35 |

## 사용 한계

이 표는 후보 추출과 데이터 결손 파악에만 쓰는 silver 판이다. 사람 판정으로 인용하거나
분류기 정답셋으로 승격할 수 없다. 사전등록된 6유형 균형 설계를 실행하려면 planning/status
3개, retrospective 10개, negotiation 12개, operations/incident 12개 이상의 추가 승인된
내부 회의가 필요하다. 새 회의는 같은 규칙으로 판정하고 dataset hash와 승인 receipt를 다시
동결해야 한다.
