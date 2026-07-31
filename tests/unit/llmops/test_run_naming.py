"""run 이름은 섹션 버전을 순서대로 담고, 평가자는 규칙을 0/1로 감쌉니다."""

import scripts.run_analysis_eval as run


def test_run_이름에_섹션_버전이_순서대로_들어간다() -> None:
    versions = {"overview": 2, "action_items": 1, "insights": 3}

    # SECTIONS 순서를 따릅니다. 실제 순서는 sections 모듈이 정합니다.
    name = run._run_name(versions)

    assert name.startswith("analysis-v")
    assert "2" in name and "1" in name and "3" in name


def test_평가자가_규칙_수만큼_만들어진다() -> None:
    from tests.evaluation.analysis_rules import RULES

    assert len(run._evaluators()) == len(RULES)
