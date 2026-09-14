**P1 4건을 먼저 해결해야 합니다.** 특히 전사 문맥 제한, 튜닝 표본 재사용, 번복 데이터의 출처 설명, 검증 통과 조건이 평가 결과를 잘못 해석하게 만듭니다.

[문서 1]( /tmp/claude-1000/-home-min-Projects-HeyMoa-heymoa-ai/00c8ece9-f5ac-4c4a-a191-679e8604e612/scratchpad/judge-prompt-principles.md)과 [문서 2](/tmp/claude-1000/-home-min-Projects-HeyMoa-heymoa-ai/00c8ece9-f5ac-4c4a-a191-679e8604e612/scratchpad/dataset-selection.md), 기존 코드·로컬 Parquet·지정 spec ref·외부 출처를 읽었습니다. 파일 수정과 유료 평가는 하지 않았습니다. 원격 ref의 최신성은 미확인입니다.

```mermaid
flowchart LR
    A["초반 발화: 금요일 출시"] --> C["산출: 금요일 출시"]
    B["후반 발화: 다음 주로 연기"] -. "문서 1의 문맥 제한으로 제외" .-> J["주장 판정"]
    A --> J
    C --> J
    J --> W["인용이 뒷받침함"]
    B --> R["최종 결정 주장이라면<br/>전사와 모순"]
```

1. **[P1][blocking] 주장 하나를 판정하는 것과 근거를 한 발화로 제한하는 것은 다릅니다.**  
   근거: `judge-prompt-principles.md:12,25`. 인용 발화만 제공하면 ‘전사 다른 곳이 뒷받침함’을 확인하지 못하고, 뒤에서 철회된 결정을 여전히 지지된 주장으로 판정합니다. [RAGAS](https://docs.ragas.io/en/stable/concepts/metrics/available_metrics/faithfulness/)도 제공된 문맥에 대한 지지 여부를 측정하며, 보지 않은 전사까지 판단하지 않습니다.  
   **수정 방향:** 판정 단위는 주장 하나로 유지하되, 인용과 전사 검색 범위를 분리하십시오. 최종 상태·번복·관계 판정에 필요한 시점과 앞뒤 문맥을 제공하고, 전사 확인이 불완전하면 ‘근거 없음’으로 확정하지 않아야 합니다.

2. **[P1][blast] 표본 확장 경로가 튜닝·판정 분리 규칙을 직접 위반합니다.**  
   근거: `dataset-selection.md:36–40,45`. train·dev로 조정한 뒤 “부족하면 161 전체”를 사용하면 조정에 사용한 회의가 판정에 들어갑니다. 관계·평가의 161 전체, 작은 표본에 사용한 AMI를 포함한 142회의 최종 평가에도 같은 문제가 있습니다.  
   **수정 방향:** 모든 lane에 공통으로 원천 회의별 split을 고정하고, 확장은 미사용 회의에서만 하십시오. 예산·결측 추정에 사용한 표본과 프롬프트·구간 조정에 사용한 표본도 기록으로 구별해야 합니다.

3. **[P1][blast] 번복 데이터는 ‘실제 회의’도, 새로 보존된 test도 아닙니다.**  
   근거: `dataset-selection.md:13,39`, [데이터 카드](/home/min/Projects/HeyMoa/heymoa-ai/datasets/cards/meetings-retraction-cases-60.yaml:22), [APP-539 평가 기록](/home/min/Projects/HeyMoa/heymoa-ai/docs/issues/APP-539-retraction-threshold/docs/eval.md:1). 카드는 `reconstructed`, 기존 기록은 “대본 8”이라고 명시하며, 그 표본의 취소 표현을 프롬프트에 반영한 기록까지 있습니다. 로컬 240행의 split은 모두 `test`지만, 이미 튜닝에 사용됐다는 사실을 되돌리지는 못합니다.  
   **수정 방향:** ‘운영 자료를 바탕으로 재구성한 개발·회귀 표본’으로 설명하고, 실제 회의 일반화 및 독립 판정 표본에서 제외하십시오. 모델 라벨 64곳은 확인된 정답 수가 아니라 위치 후보 수로 표시해야 합니다.

4. **[P1][blocking] 제안한 검증 절차를 기존 `verified` 값에 연결하면 실패한 판정자가 통과합니다.**  
   근거: `judge-prompt-principles.md:30`, [verification.py:91](/home/min/Projects/HeyMoa/heymoa-ai/benchmarks/grading/verification.py:91), [verification.py:338](/home/min/Projects/HeyMoa/heymoa-ai/benchmarks/grading/verification.py:338). 현재 `is_verified`는 주입 반응을 검사하지 않고, 앵커도 `.grade`만 비교합니다. 모든 주입의 `reacted=False`여도 앵커·평균 잡음 조건만 맞으면 통과합니다. 주장 라벨이나 순서·문구 변형 실패도 통과 조건에 들어갈 자리가 없습니다.  
   **수정 방향:** 등급·주장 라벨·주입·불변성 검증별 필수 조건과 ‘미실행/결측/실패’를 명시하십시오. 기존 통과값을 그대로 재사용하면 안 됩니다.

5. **[P2][local] 주장 분해 규약과 정보 손실의 비교 방향이 빠졌습니다.**  
   근거: `judge-prompt-principles.md:12,24–26`, `dataset-selection.md:38`. “민수가 금요일에 배포한다”를 하나로 분해하면 담당과 기한 오류가 한 건이고, 여러 주장으로 분해하면 분모·오류 수가 달라집니다. 또한 후보 산출만 분해하면 후보에서 사라진 내용은 여전히 측정할 수 없습니다. [FActScore](https://arxiv.org/abs/2305.14251)는 사실 정밀도 측정이지 누락 회수율 측정이 아닙니다.  
   **수정 방향:** 독립 검증 가능한 최소 명제, 부정·시점·주체 보존, 중복 병합 규약을 적으십시오. 손실은 고정된 기준 요약 주장→후보 요약 포함 여부로, 환각은 후보 주장→전사 지지 여부로 구별하고, 기준 요약 자체의 오류도 별도로 표시하십시오.

6. **[P2][local] 단위마다 한 번 섞는 방식은 인용 논문의 편향 완화 방식과 다릅니다.**  
   근거: `judge-prompt-principles.md:14`. [해당 논문 §3.1](https://arxiv.org/html/2602.02219v1)은 동일 표본에 균형 순열을 여러 번 적용하고 집계합니다. 지문으로 순서 하나를 고정하면 편향도 그 표본에 고정됩니다. 지문에 후보 산출이 포함되면 브랜치 변경과 선택지 순서 변경까지 함께 일어납니다.  
   **수정 방향:** 현재 방식을 비용 절감용 가설로 표시하십시오. 검증 표본에서 균형 순열 효과를 확인하고, 실제 비교에서는 후보 내용과 독립적인 짝 ID로 순서를 맞추며 라벨 의미·스키마의 매핑을 고정해야 합니다.

7. **[P2][local] `reason` 필드 순서 변경만으로 ‘판단 후 점수’를 보장하지는 못합니다.**  
   근거: `judge-prompt-principles.md:11,26`, [rubric.py:72](/home/min/Projects/HeyMoa/heymoa-ai/benchmarks/grading/rubric.py:72). [OpenAI 원문](https://developers.openai.com/api/docs/guides/evaluation-best-practices)은 이유를 먼저 판단하게 하는 권고입니다. 스키마 속성 순서의 효과를 입증한 것은 아닙니다. [Autorubric](https://arxiv.org/html/2603.00077v3)의 조절 대상도 thinking 수준·토큰 예산이며, 출력 이유 생략과 동일하지 않습니다. 실제 provider가 필드 순서를 어떻게 따르는지는 미확인입니다.  
   **수정 방향:** 지시문·출력 순서·추론 예산을 구별해서 비교하십시오. 세 지표에 이유를 항상 남긴다는 사용자 결정은 유지하고, 이유 생략은 별도 실험 조건으로만 다루십시오.

8. **[P2][local] κ를 모든 일치율의 대체값으로 쓰면 앵커와 사람 큐의 의미가 왜곡됩니다.**  
   근거: `judge-prompt-principles.md:16`, [verification.py:102](/home/min/Projects/HeyMoa/heymoa-ai/benchmarks/grading/verification.py:102). 기존 앵커는 중간 등급 ±1을 허용하므로 exact κ와 통과 기준이 다릅니다. 두 모델의 합의 사례만 확정한 앵커에서 주석자 κ를 계산하면 합의율은 구조적으로 부풀려집니다. 불일치·경계만 모은 사람 큐도 전체 표본을 대표하지 않습니다.  
   **수정 방향:** 합의 전 독립 주석 전체에서 κ를 계산하고, 등급에는 가중 방식, 명목 라벨에는 비가중 방식을 명시하십시오. exact 일치율·혼동행렬·표본 수·결측률을 함께 보고하며, 사람 큐 결과는 조건부 결과로 표시하십시오. [관련 연구](https://arxiv.org/abs/2606.19544)는 일관성이 타당성을 대신하지 못한다는 점도 강조합니다.

9. **[P2][local] 문구 변형·장황함 검증을 기존 잡음 바닥·회귀 주입으로 처리할 수 없습니다.**  
   근거: `judge-prompt-principles.md:15,18`, [verification.py:305](/home/min/Projects/HeyMoa/heymoa-ai/benchmarks/grading/verification.py:305), [verification.py:330](/home/min/Projects/HeyMoa/heymoa-ai/benchmarks/grading/verification.py:330). 현재 잡음 바닥은 단위별 차이가 아닌 평균 차이입니다. `[1,5]→[5,1]`도 잡음 0입니다. 회귀 주입은 점수가 떨어져야 성공하지만, 같은 내용 늘여 쓰기는 내용 지표가 유지돼야 성공입니다.  
   **수정 방향:** 같은 프롬프트 재시험, 의미 동등 문구 변형, 의미 보존 산출 변형, 실제 오류 주입을 별도 검증으로 두십시오. 주장 분해 결과를 고정한 라벨 일치와 분해부터 다시 수행한 전체 경로 일치도 구별해야 합니다. [JudgeSense](https://arxiv.org/html/2604.23478v1)의 변형 동등성 확인·퇴행적 동일 라벨 출력 문제도 반영하십시오.

10. **[P2][local] 기준선 재사용에 필요한 판정 버전 고정과 정보 차단 규약이 없습니다.**  
    근거: `judge-prompt-principles.md:9,25,30`, `dataset-selection.md:45–47`, [verification.py:275](/home/min/Projects/HeyMoa/heymoa-ai/benchmarks/grading/verification.py:275). 현재 코드는 판정 모델명만 대조합니다. 같은 모델명으로 루브릭·분해·정규화가 바뀌면 기준선 점수와 후보 점수의 차이에 평가 방법 변화가 섞입니다. 또한 문서의 ‘다른 계열’ 조건만 따르면 Claude가 앵커 주석과 최종 판정을 겸하는 구성도 허용됩니다.  
    **수정 방향:** 분해 모델·프롬프트·루브릭·정규화·선택지 순서까지 평가 버전을 고정하십시오. 변경 시 저장된 기준선 산출도 같은 버전으로 재채점하면 제품 기준선은 재사용할 수 있습니다. 판정 입력에서는 브랜치명·모델명·기존 점수·앵커 정답과 이유를 숨기고, 지정 spec의 앵커 작성자와 판정자 분리도 명시하십시오.

11. **[P2][local] 네 라벨 밖의 결측 상태를 닫힌 선택지와 연결하는 규약이 없습니다.**  
    근거: `judge-prompt-principles.md:26`, [eval.md:40](/home/min/Projects/HeyMoa/heymoa-ai/docs/llmops/eval.md:40), [run.py:191](/home/min/Projects/HeyMoa/heymoa-ai/benchmarks/grading/run.py:191). 전사가 잘렸거나 판정자가 거절한 경우는 ‘근거 없음’이 아닙니다. 제품의 올바른 거절, 빈 산출, 주장 분해 실패도 각각 의미가 다릅니다. 이를 모두 제외하면 어려운 응답이 빠진 조건의 헛것률이 좋아집니다.  
    **수정 방향:** 네 의미 라벨은 유지하되 별도 상태 필드로 제품 거절·해당 없음·입력 불충분·판정 실패를 기록하십시오. 유효 분모, 제외 수, 조건별 결측률과 비교 가능한 공통 표본을 함께 명시해야 합니다.

12. **[P2][local] ‘회의 수→판정 단위 수’와 반복 표본의 집계 규칙이 빠졌습니다.**  
    근거: `dataset-selection.md:3,36–41,48`, [definition.py:28](/home/min/Projects/HeyMoa/heymoa-ai/benchmarks/experiment/definition.py:28). 하한은 100인데, test 6회의 배치 수나 관계·관찰 수는 확인되지 않았습니다. 같은 번복 위치 64개를 두 조건으로 평가해 128개로 세어도 원천 위치는 64개입니다. 한 회의에서 나온 주장 100개 역시 회의 100개의 다양성을 제공하지 않습니다.  
    **수정 방향:** 조건·지표별 고유 단위 수와 원천 회의 수를 함께 기록하고, 반복 회차·조건 수를 표본 증가로 세지 마십시오. UNCERTAIN 등 하위 집단도 별도 하한을 확인하고, 불확실성은 회의 단위 군집을 고려해 추정하십시오. 현재 단계별 실제 유효 단위 수는 미확인입니다.

13. **[P2][local] 시점 규칙 240건으로 프로젝트 변경의 LLM 품질을 대표할 수 없습니다.**  
    근거: `dataset-selection.md:17,40`, 로컬 `datasets/store/temporal-contract-cases-240/curated/cases.parquet`. 확인한 데이터는 `revision·valid_at·recorded_at` 이벤트와 `expected_revision` 조회입니다. 자연어 회의, 승인 항목 선택, 담당·기한 추출을 판정할 입력이 없습니다.  
    **수정 방향:** 이 단계의 완료 범위를 ‘시간·revision 규칙 층’으로 한정하십시오. 프로젝트 변경 lane 전체의 벤치마크 완료를 선언하려면 전사와 승인 항목, 변경 근거를 연결하는 별도 표본이 필요합니다.

14. **[P2][local] 참조 데이터 후보를 현재 로컬 적재 형태만으로 너무 일찍 제외했습니다.**  
    근거: `dataset-selection.md:18,29–30`. 로컬 MeetingBank에는 참조 요약이 없지만 [원본 MeetingBank](https://meetingbank.github.io/)에는 요약이 있습니다. QMSum은 검색 전용 데이터가 아니라 [질의 기반 회의 요약 데이터](https://github.com/Yale-LILY/QMSum)이며, [ELITR](https://aclanthology.org/2022.lrec-1.340.pdf)도 회의록을 제공합니다. 특히 빠진 [ExplainMeetSum](https://aclanthology.org/2023.acl-long.731/)은 요약 문장과 사람이 표시한 근거 발화를 연결해 이번 인용 판정 검증과 직접 맞습니다.  
    **수정 방향:** 원본의 참조 보유 여부와 로컬 적재 여부를 별도 열로 두십시오. 당장 주 표본을 바꿀 필요는 없지만, 사람 검토를 줄일 참조 대조 후보로 남겨야 합니다. QMSum·ExplainMeetSum·AMI의 원천 회의 겹침은 함께 관리해야 하며, 추가 참조의 로컬 연결 가능성은 미확인입니다.

15. **[P2][local] 모든 판정 입력의 마크다운 제거는 유지하기로 한 사용자 행동 등급을 바꿉니다.**  
    근거: `judge-prompt-principles.md:17`, [scale.yaml](/home/min/Projects/HeyMoa/heymoa-ai/benchmarks/grading/rubrics/scale.yaml:5). 표의 행·열 관계, 목록의 상하 관계를 평문으로 펴면 의미가 달라질 수 있습니다. 표현 수정이 필요한 4등급 산출을 정규화가 먼저 고쳐 주는 문제도 있습니다. [인용 연구](https://arxiv.org/abs/2604.23178)의 스타일 편향 관측이 모든 구조 제거를 정당화하지는 않습니다.  
    **수정 방향:** 내용 지표용 정규화와 화면 사용성 등급 입력을 구별하십시오. 내용 판정에서도 구조·인용 연결을 보존하고, 정규화 전후 의미 보존을 확인해야 합니다.

16. **[P2][local] 비용 추정이 다중 판정의 증폭과 기준선 호환 비용을 다루지 않습니다.**  
    근거: `judge-prompt-principles.md:12–16`, `dataset-selection.md:47`. 분해·주장별 라벨·짝비교 두 번·문구 변형·두 계열 주석·앵커 재현이 겹칩니다. “두 호출”이 전체 산출당 두 번인지, 분해 한 번과 주장별 N번인지도 불명확합니다.  
    **수정 방향:** 산출 수·주장 수·검증 반복 수별 호출 계획과 토큰 상한을 적으십시오. 분해 결과와 기준선 주석은 버전별로 재사용하고, 원본 재시험은 녹음 재생 없이 수행해야 합니다. 예산 중단 시 검증 상태와 남은 단위도 기록해야 합니다.

17. **[P3][local] 외부 연구의 수치에 적용 범위와 버전이 빠졌습니다.**  
    근거: `judge-prompt-principles.md:12,16–18,32–45`. FActScore의 2%는 해당 전기 생성 실험의 자동 추정 결과이지 한국어 주장별 오판율 보장이 아닙니다. κ와 exact 일치의 33–41%p 차이도 MT-Bench 관측입니다. BabelJudge의 실측은 한국어를 포함하지 않은 네 언어와 특정 모델 구성입니다.  
    **수정 방향:** 수치 옆에 과제·언어·모델·논문 버전을 적고, 한국어 적용은 검증할 가설로 표시하십시오. 출처와 일치하는 수치 자체를 삭제할 필요는 없습니다. [FActScore](https://arxiv.org/abs/2305.14251), [Reliability without Validity](https://arxiv.org/abs/2606.19544), [BabelJudge](https://arxiv.org/html/2606.22329v1).

18. **[P3][local] 순서 교환 불일치를 무승부로 세는 인용은 맞지만, 원인은 따로 보존해야 합니다.**  
    근거: `judge-prompt-principles.md:13`. [MT-Bench 논문 §3.3](https://arxiv.org/html/2306.05685v4)은 실제로 이 보수적 집계를 사용합니다. 다만 양쪽 순서에서 모두 동등하다고 판정한 경우와, 항상 첫 번째를 골라 상충한 경우를 같은 값만으로 저장하면 순서 편향을 진단하지 못합니다.  
    **수정 방향:** 최종 무승부 집계는 유지하되 원시 두 응답과 `동등/순서 불일치/판정 실패`를 별도로 보존하십시오.

P1 4건 · P2 12건 · P3 2건
exit=0
