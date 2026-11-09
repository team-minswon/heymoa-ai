"""공개 회의록 id 의 `/` 가 샘플 파일 이름에서 하위 폴더가 되지 않는가."""

from pathlib import Path

from benchmarks.datasets.loading import case_id_of, sample_file_name


def test_slash_ids_round_trip_through_file_names(tmp_path: Path) -> None:
    case_id = "simd/2021/SIMD-07-09.md"

    assert case_id_of(tmp_path / sample_file_name(case_id)) == case_id


def test_slash_ids_stay_in_one_folder() -> None:
    assert "/" not in sample_file_name("meetings/2021-07/july-14.md")
