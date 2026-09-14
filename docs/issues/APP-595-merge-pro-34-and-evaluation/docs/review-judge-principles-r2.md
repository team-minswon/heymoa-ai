**1회차 18건 중 해소 11건, 부분 해소 7건입니다. 새 지적은 P2 1건·P3 4건입니다.** 사용자 결정은 유지하고, 설계의 모순과 실행 조건만 검토했습니다.

검토 기준은 HEAD `0dc165d3`의 코드와 현재 작업 디렉터리의 미추적 개정본입니다. 파일 수정·평가 실행은 하지 않았습니다. 외부 논문 원문과 데이터셋 실물은 이번 회차에 재검증하지 않았으므로 출처·수치의 정확성은 미확인입니다. 아래의 **해소는 문서상 해소**를 뜻합니다.

`J`는 `judge-prompt-principles.md`, `D`는 `dataset-selection.md`입니다.

| 1회차 지적 | 판정 | 개정본 근거와 남은 점 |
|---|---|---|
| 1. P1 근거 문맥 제한 | **부분 해소** | [J:15](/home/min/Projects/HeyMoa/heymoa-ai/.worktrees/app-595/docs/issues/APP-595-merge-pro-34-and-evaluation/docs/judge-prompt-principles.md:15), [J:32](/home/min/Projects/HeyMoa/heymoa-ai/.worktrees/app-595/docs/issues/APP-595-merge-pro-34-and-evaluation/docs/judge-prompt-principles.md:32): 인용 밖 전사와 입력 불충분 상태를 추가했습니다. 다만 “그 주장의 시점 이후”를 강조하고, 앞선 정의·조건·대명사 선행사를 포함하는 검색 범위와 완전성 기준은 남았습니다. |
| 2. P1 튜닝·판정 표본 혼입 | **해소** | [D:9–19](/home/min/Projects/HeyMoa/heymoa-ai/.worktrees/app-595/docs/issues/APP-595-merge-pro-34-and-evaluation/docs/dataset-selection.md:9): lane 공통 원천 회의 분할, 비용 추정 표본의 `tune` 귀속, 미사용 회의에서의 확장을 명시했습니다. |
| 3. P1 번복 데이터 출처·오염 | **해소** | [D:35](/home/min/Projects/HeyMoa/heymoa-ai/.worktrees/app-595/docs/issues/APP-595-merge-pro-34-and-evaluation/docs/dataset-selection.md:35): 재구성 대본·개발 및 회귀 전용·64개는 위치 후보라고 바로잡았습니다. |
| 4. P1 검증 통과 조건 | **부분 해소** | [J:41–50](/home/min/Projects/HeyMoa/heymoa-ai/.worktrees/app-595/docs/issues/APP-595-merge-pro-34-and-evaluation/docs/judge-prompt-principles.md:41): 기존 통과값 재사용을 금지했습니다. 그러나 “단위별 불일치율”, “둘을 따로 보고”는 측정 항목이지 통과 조건이 아닙니다. 모든 검증이 실행됐지만 일부 실패·결측인 경우의 전체 상태, 적용 대상이 없는 주입 처리도 미정입니다. |
| 5. P2 주장 분해·손실 방향 | **해소** | [J:25–28](/home/min/Projects/HeyMoa/heymoa-ai/.worktrees/app-595/docs/issues/APP-595-merge-pro-34-and-evaluation/docs/judge-prompt-principles.md:25): 최소 명제·주체와 시점 보존·중복 병합·기준→후보와 후보→전사 방향·오류 기준 주장 제외를 명시했습니다. |
| 6. P2 선택지 순서 편향 | **부분 해소** | [J:17](/home/min/Projects/HeyMoa/heymoa-ai/.worktrees/app-595/docs/issues/APP-595-merge-pro-34-and-evaluation/docs/judge-prompt-principles.md:17): 균형 순열 검증과 비용 절감 가설을 구분했습니다. 다만 조건 사이에서 같은 주장을 연결할 ID 규약과 선택지→라벨 매핑은 없습니다. 기존 `section-index` ID는 항목 삽입만으로 달라집니다([subjects.py:34](/home/min/Projects/HeyMoa/heymoa-ai/.worktrees/app-595/benchmarks/grading/subjects.py:34)). |
| 7. P2 이유 순서·추론 예산 혼동 | **해소** | [J:13](/home/min/Projects/HeyMoa/heymoa-ai/.worktrees/app-595/docs/issues/APP-595-merge-pro-34-and-evaluation/docs/judge-prompt-principles.md:13): 지시문·스키마 순서·추론 예산을 구분하고 이유 상시 보존과 provider 동작 미확인을 명시했습니다. |
| 8. P2 κ 적용 대상 | **해소** | [J:19](/home/min/Projects/HeyMoa/heymoa-ai/.worktrees/app-595/docs/issues/APP-595-merge-pro-34-and-evaluation/docs/judge-prompt-principles.md:19), [J:49](/home/min/Projects/HeyMoa/heymoa-ai/.worktrees/app-595/docs/issues/APP-595-merge-pro-34-and-evaluation/docs/judge-prompt-principles.md:49): 합의 전 독립 주석, 가중·비가중 구분, 보조 통계, 사람 큐의 조건부 해석, 앵커 허용 오차를 분리했습니다. |
| 9. P2 재시험·불변성·주입 혼동 | **해소** | [J:41–50](/home/min/Projects/HeyMoa/heymoa-ai/.worktrees/app-595/docs/issues/APP-595-merge-pro-34-and-evaluation/docs/judge-prompt-principles.md:41): 네 검증을 분리하고 평균 상쇄 문제, 퇴행, 분해 고정과 전체 경로를 구분했습니다. 통과 조건의 잔여분은 4번에 셌습니다. |
| 10. P2 평가 버전·정보 차단 | **해소** | [J:11](/home/min/Projects/HeyMoa/heymoa-ai/.worktrees/app-595/docs/issues/APP-595-merge-pro-34-and-evaluation/docs/judge-prompt-principles.md:11), [J:36–37](/home/min/Projects/HeyMoa/heymoa-ai/.worktrees/app-595/docs/issues/APP-595-merge-pro-34-and-evaluation/docs/judge-prompt-principles.md:36): 평가 버전, 기준선 재채점, 입력 정보 차단, 앵커 주석자와 판정자 분리를 명시했습니다. |
| 11. P2 네 라벨 밖 결측 상태 | **부분 해소** | [J:32](/home/min/Projects/HeyMoa/heymoa-ai/.worktrees/app-595/docs/issues/APP-595-merge-pro-34-and-evaluation/docs/judge-prompt-principles.md:32): 상태 필드와 분모·결측 보고는 추가됐습니다. 그러나 빈 산출, 잘못된 제품 거절, 주장 분해 실패의 귀속은 없습니다. 주장 0개인 응답을 분모에서 제외할지 실패로 셀지 아직 결정할 수 없습니다. |
| 12. P2 회의→판정 단위·반복 집계 | **해소** | [D:23–26](/home/min/Projects/HeyMoa/heymoa-ai/.worktrees/app-595/docs/issues/APP-595-merge-pro-34-and-evaluation/docs/dataset-selection.md:23): 고유 단위·회의 수 병기, 반복 제외, 군집 고려, 하위 집단 하한을 명시했습니다. 실제 유효 수는 문서대로 미확인입니다. |
| 13. P2 시간 규칙으로 LLM 품질 대표 | **해소** | [D:43](/home/min/Projects/HeyMoa/heymoa-ai/.worktrees/app-595/docs/issues/APP-595-merge-pro-34-and-evaluation/docs/dataset-selection.md:43), [D:64](/home/min/Projects/HeyMoa/heymoa-ai/.worktrees/app-595/docs/issues/APP-595-merge-pro-34-and-evaluation/docs/dataset-selection.md:64): 완료 범위를 시간·revision 규칙 층으로 제한했습니다. |
| 14. P2 참조 데이터 조기 제외 | **부분 해소** | [D:39–42](/home/min/Projects/HeyMoa/heymoa-ai/.worktrees/app-595/docs/issues/APP-595-merge-pro-34-and-evaluation/docs/dataset-selection.md:39), [D:69](/home/min/Projects/HeyMoa/heymoa-ai/.worktrees/app-595/docs/issues/APP-595-merge-pro-34-and-evaluation/docs/dataset-selection.md:69): 원본·로컬 참조를 분리하고 후보를 복원했습니다. 다만 1회차가 요구한 ExplainMeetSum까지 포함하는 원천 회의 겹침 관리가 명시되지 않았습니다. 실제 연결 가능성도 미확인입니다. |
| 15. P2 정규화가 사용성 등급 변경 | **해소** | [J:20](/home/min/Projects/HeyMoa/heymoa-ai/.worktrees/app-595/docs/issues/APP-595-merge-pro-34-and-evaluation/docs/judge-prompt-principles.md:20), [J:47](/home/min/Projects/HeyMoa/heymoa-ai/.worktrees/app-595/docs/issues/APP-595-merge-pro-34-and-evaluation/docs/judge-prompt-principles.md:47): 내용 입력만 정규화하고 구조·인용을 보존하며, 사용성 등급은 원형을 사용합니다. |
| 16. P2 다중 판정 비용 | **부분 해소** | [J:54](/home/min/Projects/HeyMoa/heymoa-ai/.worktrees/app-595/docs/issues/APP-595-merge-pro-34-and-evaluation/docs/judge-prompt-principles.md:54): 주장 수에 따른 증폭·재사용·실재시험·중단 기록을 추가했습니다. 호출식에는 유지하는 등급 채점, 두 모델의 앵커 작성, 균형 순열·산출 불변성·전체 분해 재실행 비용이 명시적으로 잡히지 않았습니다. |
| 17. P3 연구 수치 범위·버전 | **부분 해소** | [J:7–21](/home/min/Projects/HeyMoa/heymoa-ai/.worktrees/app-595/docs/issues/APP-595-merge-pro-34-and-evaluation/docs/judge-prompt-principles.md:7), [J:72–81](/home/min/Projects/HeyMoa/heymoa-ai/.worktrees/app-595/docs/issues/APP-595-merge-pro-34-and-evaluation/docs/judge-prompt-principles.md:72): 한국어 적용을 가설로 낮추고 과제·언어 범위를 보강했습니다. 논문 버전과 수치에 대응하는 구체적 모델 구성은 여전히 빠졌습니다. |
| 18. P3 무승부 원인 보존 | **해소** | [J:16](/home/min/Projects/HeyMoa/heymoa-ai/.worktrees/app-595/docs/issues/APP-595-merge-pro-34-and-evaluation/docs/judge-prompt-principles.md:16): 원시 두 응답과 동등·순서 불일치·판정 실패를 별도로 보존합니다. |

새 지적은 다음과 같습니다. 기존 지적의 잔여분과 중복해서 세지 않았습니다.

```mermaid
sequenceDiagram
    participant T as 전사
    participant P as 실시간 산출
    participant J as 개정 판정자
    T->>P: 배치 1 — 금요일 출시
    P->>J: 현재 결정은 금요일 출시
    T->>J: 배치 2 — 다음 주로 연기
    Note over P,J: 산출 시점 이후 전사를 무조건 적용하면<br/>당시 맞았던 결정을 모순으로 판정합니다
```

- **[P2][local] 후속 전사를 보는 규칙에 실시간 판정의 기준 시점이 없습니다.**  
  **무엇:** [J:15](/home/min/Projects/HeyMoa/heymoa-ai/.worktrees/app-595/docs/issues/APP-595-merge-pro-34-and-evaluation/docs/judge-prompt-principles.md:15), [J:60](/home/min/Projects/HeyMoa/heymoa-ai/.worktrees/app-595/docs/issues/APP-595-merge-pro-34-and-evaluation/docs/judge-prompt-principles.md:60)의 공통 지시에는 배치 종료 시점이라는 상한이 없습니다.  
  **어떻게:** 배치 1에서 확정한 출시일을 배치 2에서 바꾼 경우, 이 지시를 배치 1의 현재 결정에 적용하면 당시 정확한 산출을 모순으로 처리합니다.  
  **왜:** 기존 [subjects.py:83–90](/home/min/Projects/HeyMoa/heymoa-ai/.worktrees/app-595/benchmarks/grading/subjects.py:83)는 배치의 `to`까지 제공하지만 개정 원칙은 이후 전사 확인을 일괄 요구합니다. **실시간 당시 상태와 회의 종료 후 최종 상태의 판정 시점을 분리**해야 합니다. 실제 새 프롬프트의 오판은 미확인입니다.

- **[P3][local] `judge`의 일회 사용 규칙이 기준선 재사용과 충돌합니다.**  
  **무엇·어떻게:** [D:14](/home/min/Projects/HeyMoa/heymoa-ai/.worktrees/app-595/docs/issues/APP-595-merge-pro-34-and-evaluation/docs/dataset-selection.md:14)를 문자 그대로 적용하면 A/B 비교에 사용한 회의를 다음 A/C 비교에 사용할 수 없습니다. 저장된 A 산출을 같은 표본에서 재채점하는 [J:36](/home/min/Projects/HeyMoa/heymoa-ai/.worktrees/app-595/docs/issues/APP-595-merge-pro-34-and-evaluation/docs/judge-prompt-principles.md:36)의 경로도 막힙니다.  
  **왜:** “한 번”과 “설정 변경”의 적용 단위가 없습니다. **고정 벤치마크의 반복 비교와 독립 최종 판정 표본을 구별**하고, 결과를 보고 조정했을 때 어떤 독립성 주장을 철회하는지 명시하십시오. 기준선 재사용 결정은 유지해야 합니다.

- **[P3][local] 분할 뿌리 61회의 배정 설명에서 7회가 빠집니다.**  
  **무엇·어떻게:** [D:17](/home/min/Projects/HeyMoa/heymoa-ai/.worktrees/app-595/docs/issues/APP-595-merge-pro-34-and-evaluation/docs/dataset-selection.md:17)의 `19+6+6+23`은 54입니다. 뒤의 “나머지 100”은 61회 밖에만 적용되어, 이 설명으로 전체 분할 목록을 만들면 7회의 처분을 정할 수 없습니다.  
  **왜:** 61회 안의 미배정 집단이 없습니다. 7회의 실제 상태는 미확인입니다. 누락인지 중복 집계인지 확인하고 처리 원칙을 적으십시오.

- **[P3][local] 새 기록 요구사항을 저장할 스키마 경로가 정해지지 않았습니다.**  
  **무엇·어떻게:** [J:54](/home/min/Projects/HeyMoa/heymoa-ai/.worktrees/app-595/docs/issues/APP-595-merge-pro-34-and-evaluation/docs/judge-prompt-principles.md:54)의 주장 수 추정·토큰 상한을 새 YAML 필드로 적으면, 현재 [definition.py:100](/home/min/Projects/HeyMoa/heymoa-ai/.worktrees/app-595/benchmarks/experiment/definition.py:100)의 `extra="forbid"` 때문에 로딩이 거부됩니다. 해당 필드는 정의돼 있지 않습니다.  
  **왜:** [D:19](/home/min/Projects/HeyMoa/heymoa-ai/.worktrees/app-595/docs/issues/APP-595-merge-pro-34-and-evaluation/docs/dataset-selection.md:19)의 분할·회의 지문 역시 현재 manifest에 전용 필드가 없습니다. 설계가 아직 구현되지 않은 것 자체는 결함이 아니지만, **스키마 확장이 선행 조건인지 별도 메타데이터에 저장할지**는 정해야 실행 지시가 구체적입니다.

- **[P3][local] 번복 위치를 모델 합의로만 선별하면 불일치 위치의 처리 경로가 사라집니다.**  
  **무엇·어떻게:** [D:63](/home/min/Projects/HeyMoa/heymoa-ai/.worktrees/app-595/docs/issues/APP-595-merge-pro-34-and-evaluation/docs/dataset-selection.md:63)은 두 모델이 일치한 위치를 표시합니다. A만 번복이라고 표시한 위치는 현재 규칙으로 확정·보류·제외 중 어디에도 배정되지 않습니다. 합의 위치만 분모로 쓰면 결과는 합의한 부분집합의 성능입니다.  
  **왜:** 불일치 후보의 보존과 분모 처리가 없습니다. 사람 검토를 늘릴 필요는 없지만, **불일치 수를 남기고 합의 표본에 한정한 결과임을 표시**하십시오. 실제 편향 크기는 미확인입니다.

지정 코드와의 대조에서도 적용 경계가 확인됩니다. `verification.py`의 등급 앵커·평균 잡음 검사는 개정본이 정확히 설명했습니다. 다만 [metrics.py:147](/home/min/Projects/HeyMoa/heymoa-ai/.worktrees/app-595/benchmarks/report/metrics.py:147)은 여전히 단일 `verified` 값만 읽고, [metrics.py:238–257](/home/min/Projects/HeyMoa/heymoa-ai/.worktrees/app-595/benchmarks/report/metrics.py:238)은 등급 유무와 `grade == 1 && evidence`로 분모·헛것률을 계산합니다. 따라서 현재 보고서를 새 주장 지표·상태 규약을 구현한 결과로 해석할 수는 없습니다. 이는 기존 지적 4·11의 적용 경계로 보았으며 새 건수에는 추가하지 않았습니다.

미해소 0건 · 부분 7건 · 새 P1 0건 · 새 P2 1건 · 새 P3 4건
exit=0
