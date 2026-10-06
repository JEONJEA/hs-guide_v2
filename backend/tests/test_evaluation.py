from hsu_guide.evaluation.runner import source_pattern
import re


def test_source_patterns_allow_pdf_character_spacing_without_changing_regex_syntax():
    pattern = r"위치: 경삼관 2층[\s\S]*학 생 복 지 팀"
    assert re.search(source_pattern(pattern), "위치: 경삼관 2층\n학생복지팀")
    assert re.search(source_pattern(pattern), "위치: 경삼관 2층\n학 생 복 지 팀")
    assert not re.search(source_pattern(pattern), "위치: 다른건물 3층\n학생복지팀")
    assert source_pattern(r"[ ]\s+abc") == r"[ ]\s+abc"
