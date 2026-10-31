import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.services.ai_service import AiSettings, RealAiService


def assert_true(condition, message):
    if not condition:
        raise AssertionError(message)


def main():
    captured = {}

    def fake_transport(url, body, headers, timeout):
        captured["url"] = url
        captured["body"] = body
        captured["headers"] = headers
        captured["timeout"] = timeout
        user_content = body["messages"][1]["content"]
        assert_true("092301101" not in user_content, "student number is not sent")
        assert_true("学生甲" not in user_content, "student name is not sent")
        return {"choices": [{"message": {"content": "真实模型模拟返回：建议保持复盘节奏，并重点关注薄弱知识点。"}}]}

    settings = AiSettings(
        provider_mode="real",
        api_base_url="https://llm.example.test/v1",
        api_key="demo-key",
        model_name="model_name_for_test",
        prompt_yaml=str(ROOT / "app" / "prompts" / "ai_reports.yaml"),
        context_max_chars=20000,
    )
    service = RealAiService(settings=settings, transport=fake_transport)
    content = service.generate(
        "student_overall",
        {
            "student_name": "学生甲",
            "student_no": "092301101",
            "overall_gpa": 3.7,
            "low_hints": [{"course_name": "高等数学", "grade_point": 1.8}],
            "course_rows": [{"course_name": "高等数学", "grade_point": 1.8, "credit": 4}],
        },
    )

    assert_true(captured["url"] == "https://llm.example.test/v1/chat/completions", "generic chat endpoint")
    assert_true(captured["body"]["model"] == "model_name_for_test", "generic MODEL_NAME used")
    assert_true(captured["headers"]["Authorization"] == "Bearer demo-key", "api key header")
    assert_true("真实模型模拟返回" in content, "content extracted")
    print("real ai service verification passed")


if __name__ == "__main__":
    main()
