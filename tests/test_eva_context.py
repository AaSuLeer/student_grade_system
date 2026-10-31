import io
import json

import pytest

from app.models import AICallLog, User
from app.services import eva_service
from app.services.ai_service import (
    AiProviderError,
    _extract_stream_text,
    _iter_sse_payloads,
    _provider_error_from_http,
    _stream_finish_reason,
)


def login(client, username):
    return client.post("/login", data={"username": username, "password": "000000"})


def test_long_context_preserves_current_question_and_recent_messages(app, monkeypatch):
    monkeypatch.setenv("EVA_CONTEXT_MAX_CHARS", "6000")
    monkeypatch.setattr(
        eva_service,
        "safe_page_context",
        lambda user, path, request_id=None: (
            "长页面",
            {"rows": [{"value": "页面数据" * 200} for _ in range(30)]},
            False,
        ),
    )
    monkeypatch.setattr(eva_service, "compress_history", lambda history, timeout: "较早对话压缩摘要")
    history = [
        {
            "role": "user" if index % 2 == 0 else "assistant",
            "content": f"HISTORY_{index}_" + ("内容" * 220),
        }
        for index in range(12)
    ]
    with app.app_context():
        user = User.query.filter_by(role="teacher").first()
        messages, field_count = eva_service.build_messages(
            user,
            "FINAL_QUESTION_SENTINEL",
            history,
            "/teacher/home",
        )

    assert messages[-1] == {"role": "user", "content": "FINAL_QUESTION_SENTINEL"}
    recent_text = "\n".join(item["content"] for item in messages[-5:-1])
    for index in range(8, 12):
        assert f"HISTORY_{index}_" in recent_text
    assert "较早对话压缩摘要" in messages[1]["content"]
    assert sum(len(item["content"]) for item in messages[1:]) <= 6000
    assert field_count > 0


def test_history_compression_falls_back_without_dropping_latest(monkeypatch):
    history = [
        {"role": "user" if index % 2 == 0 else "assistant", "content": f"消息{index}" + "x" * 300}
        for index in range(8)
    ]
    monkeypatch.setattr(eva_service, "_llmlingua_enabled", lambda: True)

    class TimedOutFuture:
        def result(self, timeout):
            raise TimeoutError()

    monkeypatch.setattr(eva_service._COMPRESS_EXECUTOR, "submit", lambda *args, **kwargs: TimedOutFuture())
    summary = eva_service.compress_history(history, timeout=0.05)

    assert len(summary) <= eva_service.HISTORY_SUMMARY_LIMIT
    assert "消息7" in summary


def test_older_history_uses_llmlingua_when_compressor_is_ready(monkeypatch):
    history = [
        {"role": "user" if index % 2 == 0 else "assistant", "content": f"较早消息{index}" + "x" * 180}
        for index in range(8)
    ]

    class ReadyFuture:
        def result(self, timeout):
            return object()

    class CompressionFuture:
        def result(self, timeout):
            return "LLMLINGUA_COMPRESSED_HISTORY"

        def add_done_callback(self, callback):
            callback(self)

    monkeypatch.setattr(eva_service, "_llmlingua_enabled", lambda: True)
    monkeypatch.setattr(eva_service, "_ensure_compressor_future", lambda: ReadyFuture())
    monkeypatch.setattr(eva_service._COMPRESS_EXECUTOR, "submit", lambda *args, **kwargs: CompressionFuture())
    summary = eva_service.compress_history(history, timeout=0.2)

    assert summary == "LLMLINGUA_COMPRESSED_HISTORY"


def test_invalid_and_cross_role_paths_fall_back_to_role_home(app):
    assert eva_service.validate_current_path("student", "/teacher/assignments") == "/student/home"
    assert eva_service.validate_current_path("teacher", "/admin/teaching") == "/teacher/home"
    assert eva_service.validate_current_path("admin", "/student/grades/1") == "/admin/home"
    assert eva_service.validate_current_path("student", "/student/grades/12?tab=detail") == "/student/grades/12"


def test_sse_parser_supports_crlf_multiline_and_residual_event():
    payload = (
        b'event: delta\r\ndata: {"choices":[{"delta":{"content":"A"}}]}\r\n\r\n'
        b'event: note\r\ndata: {"line":\r\ndata: "two"}\r\n\r\n'
        b'event: delta\ndata: {"choices":[{"delta":{"content":[{"text":"B"}]}}]}'
    )
    events = list(_iter_sse_payloads(io.BytesIO(payload), chunk_size=11))

    assert len(events) == 3
    assert _extract_stream_text(json.loads(events[0])) == "A"
    assert json.loads(events[1])["line"] == "two"
    assert _extract_stream_text(json.loads(events[2])) == "B"


def test_stream_helpers_support_object_content_and_truncation():
    event = {
        "choices": [
            {
                "delta": {"content": {"text": "对象文本"}},
                "finish_reason": "length",
            }
        ]
    }

    assert _extract_stream_text(event) == "对象文本"
    assert _stream_finish_reason(event) == "length"


def test_provider_invalid_short_error_is_classified_and_sanitized():
    exc = _provider_error_from_http(
        400,
        json.dumps(
            {
                "error": {
                    "code": "invalid_parameter",
                    "message": "invalid value ***short",
                    "request_id": "provider-123",
                }
            }
        ),
    )

    assert isinstance(exc, AiProviderError)
    assert exc.code == "invalid_request"
    assert exc.request_id == "provider-123"
    assert "***short" in str(exc)


def test_stream_error_returns_code_request_id_and_is_logged(app, client, monkeypatch):
    class FailingService:
        def stream_messages(self, messages, max_tokens=None):
            raise AiProviderError("invalid value ***short", code="invalid_request", request_id="provider-123")
            yield

    monkeypatch.setattr("app.routes.eva.eva_stream_service", lambda: FailingService())
    login(client, "admin001")
    response = client.post(
        "/ai/eva/stream",
        json={"message": "解释当前页面", "history": [], "current_path": "/admin/home"},
    )
    body = response.get_data(as_text=True)

    assert response.status_code == 200
    assert "event: error" in body
    assert '"code": "invalid_request"' in body
    assert "invalid value" not in body
    with app.app_context():
        log = AICallLog.query.filter_by(call_type="eva_chat", status="failed").order_by(
            AICallLog.ai_call_log_id.desc()
        ).first()
        assert log is not None
        assert log.task_id
        assert "invalid_request" in log.failure_reason
