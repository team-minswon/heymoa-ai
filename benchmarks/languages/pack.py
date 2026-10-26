from dataclasses import dataclass

from benchmarks.grading.models.judge_text import JudgeText, load_judge_text
from benchmarks.grading.models.rubric import Rubric, Scale, load_rubric, load_scale
from heymoa.domain.value_objects.language import Language
from heymoa.infrastructure.policies.loading import Policies, load_policies

__all__ = ["LanguagePack", "load_language_pack"]


@dataclass(frozen=True, slots=True)
class LanguagePack:
    """한 언어로 도는 실험이 쓰는 자원입니다. 실행기·preflight·채점은 언어 값 대신 이것을 받습니다."""

    language: Language
    policies: Policies
    """그 언어의 지시문 묶음을 `prompt_fallbacks` 에 채운 배포 정책입니다."""

    judge_text: JudgeText
    """등급 판정자 지시의 문장과 라벨입니다."""

    def rubric(self, name: str) -> Rubric:
        return load_rubric(name, self.language)

    def scale(self) -> Scale:
        return load_scale(self.language)


def load_language_pack(language: Language) -> LanguagePack:
    return LanguagePack(language, load_policies(language=language), load_judge_text(language))
