import json
import os
import uuid
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from urllib import error, request

from flask import current_app, has_app_context

from app.extensions import db
from app.models import AICallLog, AIReport
from app.services.snapshot_service import (
    AI_STUDENT_COURSE,
    AI_STUDENT_OVERALL,
    AI_TEACHER_CLASS,
    _float,
    _published_grades_for_assignment,
    _published_grades_for_student,
    _student_overall_chart_data,
    _teacher_class_chart_data,
)


ROOT = Path(__file__).resolve().parents[2]
DEFAULT_PROMPT_PATH = ROOT / "app" / "prompts" / "ai_reports.yaml"
SENSITIVE_KEYS = {
    "student_id",
    "student_name",
    "student_no",
    "teacher_id",
    "teacher_name",
    "teacher_no",
    "grade_id",
    "class_id",
    "class_name",
    "semester_id",
    "user_id",
}


class AiServiceError(RuntimeError):
    pass


class AiProviderError(AiServiceError):
    def __init__(self, message, code="provider_error", request_id=None):
        super().__init__(message)
        self.code = code
        self.request_id = request_id


@dataclass
class AiSettings:
    provider_mode: str = "mock"
    api_base_url: str = ""
    api_key: str = ""
    request_format: str = "chat_completions"
    model_name: str = ""
    timeout_seconds: int = 30
    temperature: float = 0.2
    max_tokens: int = 700
    retry_count: int = 1
    prompt_yaml: str = str(DEFAULT_PROMPT_PATH)
    llmlingua_enabled: bool = True
    llmlingua_model_name: str = "microsoft/llmlingua-2-xlm-roberta-large-meetingbank"
    context_max_chars: int = 8000
    context_compress_rate: float = 0.65

    @classmethod
    def from_env(cls):
        return cls(
            provider_mode=os.getenv("AI_PROVIDER_MODE", "mock").strip().lower(),
            api_base_url=os.getenv("AI_API_BASE_URL", "").strip(),
            api_key=os.getenv("AI_API_KEY", "").strip(),
            request_format=os.getenv("AI_REQUEST_FORMAT", "chat_completions").strip(),
            model_name=os.getenv("MODEL_NAME", "").strip(),
            timeout_seconds=_int_env("AI_TIMEOUT_SECONDS", 30),
            temperature=_float_env("AI_TEMPERATURE", 0.2),
            max_tokens=_int_env("AI_MAX_TOKENS", 700),
            retry_count=_int_env("AI_RETRY_COUNT", 1),
            prompt_yaml=os.getenv("AI_PROMPT_YAML", str(DEFAULT_PROMPT_PATH)).strip(),
            llmlingua_enabled=_bool_env("LLMLINGUA_ENABLED", True),
            llmlingua_model_name=os.getenv(
                "LLMLINGUA_MODEL_NAME",
                "microsoft/llmlingua-2-xlm-roberta-large-meetingbank",
            ).strip(),
            context_max_chars=_int_env("AI_CONTEXT_MAX_CHARS", 8000),
            context_compress_rate=_float_env("LLMLINGUA_COMPRESS_RATE", 0.65),
        )


def _int_env(name, default):
    try:
        return int(os.getenv(name, default))
    except (TypeError, ValueError):
        return default


def _float_env(name, default):
    try:
        return float(os.getenv(name, default))
    except (TypeError, ValueError):
        return default


def _bool_env(name, default):
    value = os.getenv(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def _read_prompt_pack(path):
    prompt_path = Path(path)
    if not prompt_path.is_absolute():
        prompt_path = ROOT / path
    if not prompt_path.exists():
        raise AiServiceError(f"AI prompt yaml not found: {prompt_path}")
    text = prompt_path.read_text(encoding="utf-8")
    try:
        import yaml  # type: ignore

        return yaml.safe_load(text)
    except Exception:
        try:
            return json.loads(text)
        except json.JSONDecodeError as exc:
            raise AiServiceError("AI prompt yaml requires PyYAML or JSON-compatible YAML.") from exc


def _sanitize_payload(value):
    if isinstance(value, dict):
        return {
            key: _sanitize_payload(item)
            for key, item in value.items()
            if key not in SENSITIVE_KEYS and not key.endswith("_id")
        }
    if isinstance(value, list):
        return [_sanitize_payload(item) for item in value]
    return value


class PromptContextManager:
    def __init__(self, settings):
        self.settings = settings
        self._compressor = None
        self._compressor_load_failed = False

    def render(self, report_type, payload):
        prompt_pack = _read_prompt_pack(self.settings.prompt_yaml)
        reports = prompt_pack.get("reports", {})
        report_prompt = reports.get(report_type)
        if not report_prompt:
            raise AiServiceError(f"AI prompt for report type {report_type} is missing.")
        safe_payload = _sanitize_payload(payload)
        payload_text = json.dumps(safe_payload, ensure_ascii=False, indent=2)
        user_prompt = report_prompt["user_template"].format(payload_json=payload_text)
        user_prompt = self._compress(user_prompt)
        return [
            {"role": "system", "content": prompt_pack["system"]},
            {"role": "user", "content": user_prompt},
        ]

    def _compress(self, text):
        if len(text) <= self.settings.context_max_chars:
            return text
        if self.settings.llmlingua_enabled:
            compressed = self._compress_with_llmlingua(text)
            if compressed:
                return compressed[: self.settings.context_max_chars]
        return text[: self.settings.context_max_chars]

    def _compress_with_llmlingua(self, text):
        if self._compressor_load_failed:
            return None
        try:
            if self._compressor is None:
                from llmlingua import PromptCompressor  # type: ignore

                self._compressor = PromptCompressor(model_name=self.settings.llmlingua_model_name)
            result = self._compressor.compress_prompt(
                text,
                rate=self.settings.context_compress_rate,
                force_tokens=["成绩", "绩点", "知识点", "建议", "课程"],
            )
            return result.get("compressed_prompt") if isinstance(result, dict) else str(result)
        except Exception:
            self._compressor_load_failed = True
            return None


class RealAiService:
    call_type = "llm_api"

    def __init__(self, settings=None, transport=None):
        self.settings = settings or AiSettings.from_env()
        self.transport = transport or self._post_json
        self.context_manager = PromptContextManager(self.settings)
        self.max_retries = self.settings.retry_count

    def generate(self, report_type, payload):
        if self.settings.request_format != "chat_completions":
            raise AiServiceError("Only chat_completions request format is currently supported.")
        if not self.settings.api_base_url:
            raise AiServiceError("AI_API_BASE_URL is not configured.")
        if not self.settings.model_name:
            raise AiServiceError("MODEL_NAME is not configured.")
        messages = self.context_manager.render(report_type, payload)
        request_body = {
            "model": self.settings.model_name,
            "messages": messages,
            "temperature": self.settings.temperature,
            "max_tokens": self.settings.max_tokens,
        }
        headers = {"Content-Type": "application/json"}
        if self.settings.api_key:
            headers["Authorization"] = f"Bearer {self.settings.api_key}"
        response_body = self.transport(
            self._chat_url(),
            request_body,
            headers,
            self.settings.timeout_seconds,
        )
        return self._extract_text(response_body)

    def stream_messages(self, messages, max_tokens=None):
        if not self.settings.api_base_url:
            raise AiServiceError("AI_API_BASE_URL is not configured.")
        if not self.settings.model_name:
            raise AiServiceError("MODEL_NAME is not configured.")
        request_body = {
            "model": self.settings.model_name,
            "messages": messages,
            "temperature": self.settings.temperature,
            "max_tokens": max_tokens or self.settings.max_tokens,
            "stream": True,
        }
        headers = {"Content-Type": "application/json", "Accept": "text/event-stream"}
        if self.settings.api_key:
            headers["Authorization"] = f"Bearer {self.settings.api_key}"
        data = json.dumps(request_body, ensure_ascii=False).encode("utf-8")
        req = request.Request(self._chat_url(), data=data, headers=headers, method="POST")
        try:
            with request.urlopen(req, timeout=self.settings.timeout_seconds) as response:
                saw_content = False
                for payload in _iter_sse_payloads(response):
                    if payload == "[DONE]":
                        break
                    try:
                        event = json.loads(payload)
                    except json.JSONDecodeError:
                        continue
                    provider_error = _provider_error_from_event(event)
                    if provider_error:
                        raise provider_error
                    delta = _extract_stream_text(event)
                    if delta:
                        saw_content = True
                        yield delta
                    finish_reason = _stream_finish_reason(event)
                    if finish_reason == "length":
                        raise AiProviderError(
                            "AI provider stopped because the output token limit was reached.",
                            code="truncated_response",
                        )
                if not saw_content:
                    raise AiProviderError("AI provider returned empty stream.", code="empty_response")
        except error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")[:2000]
            provider_error = _provider_error_from_http(exc.code, detail, exc.headers)
            raise provider_error from exc
        except TimeoutError as exc:
            raise AiProviderError("AI provider request timed out.", code="timeout") from exc
        except error.URLError as exc:
            reason = getattr(exc, "reason", exc)
            code = "timeout" if isinstance(reason, TimeoutError) else "network_error"
            raise AiProviderError(f"AI provider stream failed: {reason}", code=code) from exc
        except AiServiceError:
            raise
        except Exception as exc:
            raise AiProviderError(f"AI provider stream failed: {exc}", code="stream_error") from exc

    def _chat_url(self):
        base = self.settings.api_base_url.rstrip("/")
        if base.endswith("/chat/completions"):
            return base
        return f"{base}/chat/completions"

    def _post_json(self, url, body, headers, timeout):
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        req = request.Request(url, data=data, headers=headers, method="POST")
        try:
            with request.urlopen(req, timeout=timeout) as response:
                return json.loads(response.read().decode("utf-8"))
        except error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="ignore")[:300]
            raise AiServiceError(f"AI provider HTTP {exc.code}: {detail}") from exc
        except Exception as exc:
            raise AiServiceError(f"AI provider request failed: {exc}") from exc

    def _extract_text(self, response_body):
        try:
            choice = response_body["choices"][0]
            message = choice.get("message") or {}
            content = message.get("content") or choice.get("text")
            if isinstance(content, list):
                content = "".join(part.get("text", "") if isinstance(part, dict) else str(part) for part in content)
            content = (content or "").strip()
        except Exception as exc:
            raise AiServiceError("AI provider response format is not recognized.") from exc
        if not content:
            raise AiServiceError("AI provider returned empty content.")
        return content


def _iter_sse_payloads(response, chunk_size=4096):
    decoder = __import__("codecs").getincrementaldecoder("utf-8")(errors="replace")
    buffer = ""
    while True:
        chunk = response.readline()
        if not chunk:
            buffer += decoder.decode(b"", final=True)
            break
        buffer += decoder.decode(chunk)
        buffer = buffer.replace("\r\n", "\n").replace("\r", "\n")
        while "\n\n" in buffer:
            block, buffer = buffer.split("\n\n", 1)
            payload = _sse_block_data(block)
            if payload is not None:
                yield payload
    payload = _sse_block_data(buffer)
    if payload is not None:
        yield payload


def _sse_block_data(block):
    data_lines = []
    for line in block.splitlines():
        if line.startswith("data:"):
            data_lines.append(line[5:].lstrip())
    if data_lines:
        return "\n".join(data_lines)
    stripped = block.strip()
    if stripped.startswith("{") and stripped.endswith("}"):
        return stripped
    return None


def _extract_stream_text(event):
    try:
        choice = event["choices"][0]
    except (KeyError, IndexError, TypeError):
        return ""
    delta = choice.get("delta") or {}
    content = delta.get("content", "")
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for part in content:
            if isinstance(part, dict):
                text = part.get("text") or part.get("content") or ""
                if isinstance(text, dict):
                    text = text.get("value", "")
                parts.append(str(text))
            elif part is not None:
                parts.append(str(part))
        return "".join(parts)
    if isinstance(content, dict):
        text = content.get("text") or content.get("content") or content.get("value") or ""
        return str(text) if text is not None else ""
    return "" if content is None else str(content)


def _stream_finish_reason(event):
    try:
        return event["choices"][0].get("finish_reason")
    except (KeyError, IndexError, TypeError, AttributeError):
        return None


def _provider_error_from_event(event):
    if not isinstance(event, dict):
        return None
    error_data = event.get("error")
    code = event.get("code")
    message = event.get("message")
    request_id = event.get("request_id") or event.get("requestId")
    if isinstance(error_data, dict):
        code = error_data.get("code") or error_data.get("type") or code
        message = error_data.get("message") or message
        request_id = error_data.get("request_id") or request_id
    if not message or (not code and "choices" in event):
        return None
    normalized = _normalize_provider_code(code, message)
    return AiProviderError(str(message), code=normalized, request_id=request_id)


def _provider_error_from_http(status, detail, headers=None):
    code = None
    message = detail or f"HTTP {status}"
    request_id = None
    try:
        payload = json.loads(detail)
        error_data = payload.get("error", payload)
        if isinstance(error_data, dict):
            code = error_data.get("code") or error_data.get("type")
            message = error_data.get("message") or payload.get("message") or message
            request_id = error_data.get("request_id") or payload.get("request_id")
    except (json.JSONDecodeError, AttributeError):
        pass
    if headers:
        request_id = request_id or headers.get("x-request-id") or headers.get("x-dashscope-request-id")
    normalized = _normalize_provider_code(code, message, status)
    return AiProviderError(str(message), code=normalized, request_id=request_id)


def _normalize_provider_code(code, message, status=None):
    text = f"{code or ''} {message or ''}".lower()
    if status == 429 or any(token in text for token in ("rate limit", "throttl", "quota")):
        return "rate_limited"
    if status in {408, 504} or "timeout" in text:
        return "timeout"
    if status == 401 or status == 403 or any(token in text for token in ("api key", "unauthorized", "authentication")):
        return "provider_auth"
    if status == 400 or any(token in text for token in ("invalid", "parameter", "bad request")):
        return "invalid_request"
    if status and status >= 500:
        return "provider_unavailable"
    return str(code or "provider_error")[:80]


class MockAiService:
    call_type = "mock_ai"
    max_retries = 0

    def generate(self, report_type, payload):
        if os.getenv("MOCK_AI_FORCE_FAIL") == "1":
            raise AiServiceError("Mock AI forced failure.")
        if report_type == AI_STUDENT_OVERALL:
            return self._student_overall(payload)
        if report_type == AI_STUDENT_COURSE:
            return self._student_course(payload)
        if report_type == AI_TEACHER_CLASS:
            return self._teacher_class(payload)
        raise AiServiceError("Unsupported report type.")

    def _student_overall(self, payload):
        low_count = len(payload.get("low_hints", []))
        gpa = payload.get("overall_gpa", 0)
        if low_count:
            return f"综合建议：当前总绩点 {gpa}，有 {low_count} 门课程需要重点巩固。建议优先复盘低绩点课程的核心知识点，并保持每周固定练习。"
        return f"综合建议：当前总绩点 {gpa}，整体表现稳定。建议继续保持预习、复盘和阶段性自测节奏。"

    def _student_course(self, payload):
        top = payload.get("knowledge_top20", [])
        course_name = payload.get("course_name", "本课程")
        if top:
            names = "、".join(item["name"] for item in top[:3])
            return f"单科建议：{course_name} 的薄弱点集中在 {names}。建议按知识点建立错题清单，并在下一轮练习中优先验证。"
        return f"单科建议：{course_name} 暂无知识点错误记录。建议结合分项成绩继续保持现有学习节奏。"

    def _teacher_class(self, payload):
        distribution = payload.get("distribution", [])
        low_count = sum(item["value"] for item in distribution if item["name"] == "0-59")
        course_name = payload.get("course_name", "本课程")
        if low_count:
            return f"教学建议：{course_name} 仍有 {low_count} 名学生未达到及格线。建议安排一次针对低分段的专题讲评，并跟踪补救练习完成情况。"
        return f"教学建议：{course_name} 班级整体达成度较好。建议继续观察中位分段学生，提供分层提升任务。"


def _get_service():
    if has_app_context() and current_app.config.get("TESTING"):
        return MockAiService()
    settings = AiSettings.from_env()
    if settings.provider_mode == "real":
        return RealAiService(settings)
    return MockAiService()


def _create_log(report_type, status, payload, service, failure_reason=None, retry_count=0):
    log = AICallLog(
        call_type=getattr(service, "call_type", "ai_service"),
        report_type=report_type,
        status=status,
        failure_reason=failure_reason,
        course_id=payload.get("course_id"),
        class_size=payload.get("class_size"),
        field_count=len(_sanitize_payload(payload)),
        retry_count=retry_count,
        task_id=uuid.uuid4().hex,
    )
    db.session.add(log)
    return log


def _save_report(report_type, owner_role, scope, payload, service, publish_event):
    last_error = None
    max_retries = max(0, getattr(service, "max_retries", 0))
    for attempt in range(max_retries + 1):
        try:
            content = service.generate(report_type, payload)
            report = AIReport(
                owner_role=owner_role,
                report_type=report_type,
                publish_event_id=publish_event.publish_event_id,
                student_id=scope.get("student_id"),
                teacher_id=scope.get("teacher_id"),
                class_id=scope.get("class_id"),
                course_id=scope.get("course_id"),
                semester_id=scope.get("semester_id"),
                report_content=content,
                generate_status="success",
                generated_at=datetime.utcnow(),
            )
            db.session.add(report)
            _create_log(report_type, "success", payload, service, retry_count=attempt)
            return
        except Exception as exc:
            last_error = exc
    report = AIReport(
        owner_role=owner_role,
        report_type=report_type,
        publish_event_id=publish_event.publish_event_id,
        student_id=scope.get("student_id"),
        teacher_id=scope.get("teacher_id"),
        class_id=scope.get("class_id"),
        course_id=scope.get("course_id"),
        semester_id=scope.get("semester_id"),
        report_content=None,
        generate_status="failed",
        generated_at=datetime.utcnow(),
    )
    db.session.add(report)
    _create_log(report_type, "failed", payload, service, failure_reason=str(last_error)[:255], retry_count=max_retries)


def generate_ai_reports_for_publish_event(assignment, publish_event, service=None):
    service = service or _get_service()
    grades = _published_grades_for_assignment(assignment)
    class_payload = _teacher_class_chart_data(assignment, grades)
    class_payload.update(
        {
            "course_id": assignment.course_id,
            "class_size": len(grades),
            "average_score": _float(sum((grade.total_score or 0) for grade in grades) / len(grades)) if grades else 0,
        }
    )
    _save_report(
        AI_TEACHER_CLASS,
        "teacher",
        {
            "teacher_id": assignment.teacher_id,
            "class_id": assignment.class_id,
            "course_id": assignment.course_id,
            "semester_id": assignment.semester_id,
        },
        class_payload,
        service,
        publish_event,
    )

    for grade in grades:
        overall_payload = _student_overall_chart_data(grade.student)
        overall_payload.update({"course_id": assignment.course_id, "class_size": len(_published_grades_for_student(grade.student))})
        _save_report(
            AI_STUDENT_OVERALL,
            "student",
            {
                "student_id": grade.student_id,
                "semester_id": assignment.semester_id,
            },
            overall_payload,
            service,
            publish_event,
        )
    db.session.commit()


def ai_status_rows():
    rows = []
    for log in AICallLog.query.order_by(AICallLog.called_at.desc(), AICallLog.ai_call_log_id.desc()).limit(100):
        rows.append(
            {
                "called_at": log.called_at,
                "call_type": log.call_type,
                "report_type": log.report_type,
                "status": log.status,
                "failure_reason": log.failure_reason or "-",
                "course_id": log.course_id or "-",
                "class_size": log.class_size if log.class_size is not None else "-",
                "field_count": log.field_count if log.field_count is not None else "-",
                "retry_count": log.retry_count,
                "task_id": log.task_id,
            }
        )
    return rows
