import json
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.services.exam_analysis_service import (
    ExamAnalysisError,
    ExamAnalysisSettings,
    QwenExamAnalyzer,
    _extract_docx,
    _parse_result,
    _remove_identity,
    _render_pdf,
    _validate_file_signature,
)
from app.services.snapshot_service import _knowledge_summary


SAMPLE_DOCX = ROOT.parent / "试卷" / "信息系统分析与设计期末考试.docx"


def assert_true(condition, message):
    if not condition:
        raise AssertionError(message)


def main():
    assert_true(_knowledge_summary([]) == ([], []), "empty knowledge summary returns a tuple")
    parsed = _parse_result(
        json.dumps(
            {
                "knowledge_errors": [
                    {"knowledge_point": "业务流程分析", "error_count": 2},
                    {"knowledge_point": "数据模型设计", "error_count": 1},
                ],
                "summary": "建议复盘业务流程和数据模型。",
            },
            ensure_ascii=False,
        )
    )
    assert_true(len(parsed["knowledge_errors"]) == 2, "structured result parsed")
    try:
        _parse_result("not-json")
        raise AssertionError("invalid JSON should fail")
    except ExamAnalysisError:
        pass

    assert_true(SAMPLE_DOCX.exists(), "sample DOCX exists")
    text, images = _extract_docx(SAMPLE_DOCX)
    assert_true("信息系统分析与设计期末考试" in text, "DOCX Chinese text extracted")
    assert_true("092301101" in text, "sample identity detected before sanitizing")
    student = SimpleNamespace(student_no="092301101", name="林嘉禾")
    sanitized = _remove_identity(text, student)
    assert_true("092301101" not in sanitized and "林嘉禾" not in sanitized, "identity removed")
    assert_true(images == [], "sample DOCX has no embedded images")

    settings = ExamAnalysisSettings(
        api_base_url="https://example.invalid/v1",
        api_key="secret",
        model_name="qwen-vl-plus",
        timeout_seconds=5,
        max_tokens=500,
        max_pages=4,
        max_text_chars=16000,
        prompt_yaml=str(ROOT / "app" / "prompts" / "exam_analysis.yaml"),
    )
    analyzer = QwenExamAnalyzer(settings)
    captured = {}

    def fake_post(body):
        captured["body"] = body
        return {
            "choices": [
                {
                    "message": {
                        "content": json.dumps(
                            {
                                "knowledge_errors": [
                                    {"knowledge_point": "需求分析", "error_count": 1}
                                ],
                                "summary": "建议复盘需求分析步骤。",
                            },
                            ensure_ascii=False,
                        )
                    }
                }
            ]
        }

    analyzer._post_json = fake_post
    result = analyzer.analyze(
        SAMPLE_DOCX,
        ".docx",
        "信息系统分析与设计",
        "课程考试",
        student,
    )
    request_text = json.dumps(captured["body"], ensure_ascii=False)
    assert_true(result["knowledge_errors"][0]["knowledge_point"] == "需求分析", "Qwen response parsed")
    assert_true("092301101" not in request_text and "林嘉禾" not in request_text, "provider request is sanitized")
    assert_true(captured["body"]["model"] == "qwen-vl-plus", "generic vision model setting used")

    import fitz

    with tempfile.TemporaryDirectory() as directory:
        pdf_path = Path(directory) / "exam.pdf"
        document = fitz.open()
        page = document.new_page()
        page.insert_text((72, 72), "Exam page")
        pixmap = page.get_pixmap()
        png_path = Path(directory) / "exam.png"
        jpg_path = Path(directory) / "exam.jpg"
        png_path.write_bytes(pixmap.tobytes("png"))
        jpg_path.write_bytes(pixmap.tobytes("jpg"))
        document.save(pdf_path)
        document.close()
        pages = _render_pdf(pdf_path, 2)
        assert_true(len(pages) == 1 and pages[0].startswith(b"\x89PNG"), "PDF rendered to image")
        pdf_parts = analyzer._file_content(pdf_path, ".pdf", student)
        png_parts = analyzer._file_content(png_path, ".png", student)
        jpg_parts = analyzer._file_content(jpg_path, ".jpg", student)
        assert_true(pdf_parts[0]["image_url"]["url"].startswith("data:image/png;base64,"), "PDF request content")
        assert_true(png_parts[0]["image_url"]["url"].startswith("data:image/png;base64,"), "PNG request content")
        assert_true(jpg_parts[0]["image_url"]["url"].startswith("data:image/jpeg;base64,"), "JPG request content")

        _validate_file_signature(".docx", SAMPLE_DOCX.read_bytes())
        _validate_file_signature(".pdf", pdf_path.read_bytes())
        _validate_file_signature(".png", png_path.read_bytes())
        _validate_file_signature(".jpg", jpg_path.read_bytes())
        for ext, data in [
            (".docx", b"broken"),
            (".pdf", b"broken"),
            (".png", b"broken"),
            (".jpg", b"broken"),
        ]:
            try:
                _validate_file_signature(ext, data)
                raise AssertionError(f"{ext} corruption should fail")
            except ExamAnalysisError:
                pass

    print("exam analysis verification passed")


if __name__ == "__main__":
    main()
