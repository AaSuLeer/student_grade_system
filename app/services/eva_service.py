import json
import os
import re
import time
import uuid
from collections import defaultdict, deque
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Lock

from flask import current_app, url_for

from app.extensions import db
from app.models import AICallLog, Grade, Student, TeachingAssignment
from app.services.admin_data import admin_home_stats
from app.services.ai_service import AiSettings, MockAiService, RealAiService, _read_prompt_pack, _sanitize_payload
from app.services.grade_service import get_student_published_grade, get_teacher_for_user
from app.services.snapshot_service import (
    student_dashboard_context,
    student_grade_detail_context,
    student_home_context,
    teacher_dashboard_context,
)


ROOT = Path(__file__).resolve().parents[2]
DEFAULT_EVA_PROMPT = ROOT / "app" / "prompts" / "eva_chat.yaml"
ROLE_LABELS = {"student": "学生", "teacher": "教师", "admin": "管理员"}
RATE_BUCKETS = defaultdict(deque)
RATE_LOCK = Lock()

RECENT_HISTORY_COUNT = 4
COMPRESSIBLE_HISTORY_COUNT = 8
HISTORY_COMPRESS_THRESHOLD = 800
HISTORY_SUMMARY_LIMIT = 1200
PAGE_LIST_LIMIT = 8
LLMLINGUA_WAIT_SECONDS = 0.2

_COMPRESS_EXECUTOR = ThreadPoolExecutor(max_workers=1, thread_name_prefix="eva-llmlingua")
_COMPRESSOR = None
_COMPRESSOR_LOCK = Lock()
_COMPRESSOR_LOAD_FAILED = False
_COMPRESSOR_FUTURE = None
_ACTIVE_COMPRESSION_LOCK = Lock()

NAVIGATION = {
    "student": {
        "student_home": ("学业档案", "student.home", ("学业档案", "个人档案", "学生首页")),
        "student_grades": ("课程成绩", "student.grades", ("课程成绩", "查看成绩", "成绩列表")),
        "student_dashboard": ("绩点看板", "student.dashboard", ("绩点看板", "学业看板", "GPA")),
        "student_rechecks": ("复核记录", "student.rechecks", ("复核记录", "复核申请")),
    },
    "teacher": {
        "teacher_home": ("授课档案", "teacher.home", ("授课档案", "教师首页")),
        "teacher_assignments": ("成绩事务", "teacher.assignments", ("成绩事务", "授课任务", "成绩录入")),
        "teacher_rechecks": ("复核事务", "teacher.rechecks", ("复核事务", "处理复核")),
        "teacher_logs": ("记录中心", "teacher.audit_logs", ("记录中心", "操作记录")),
    },
    "admin": {
        "admin_home": ("系统总览", "admin.home", ("系统总览", "管理员首页")),
        "admin_users": ("用户权限", "admin.users", ("用户权限", "用户管理")),
        "admin_data": ("数据档案", "admin.data", ("数据档案", "基础数据")),
        "admin_teaching": ("教学配置", "admin.teaching", ("教学配置", "授课关系", "修课关系")),
        "admin_approvals": ("审批日志", "admin.approvals", ("审批日志", "修改审批")),
        "admin_ai": ("AI 状态", "admin.ai_status", ("AI 状态", "AI 设置", "模型状态")),
    },
}

ROLE_PATHS = {
    "student": (
        re.compile(r"^/student/(?:home|dashboard|grades|rechecks)$"),
        re.compile(r"^/student/grades/\d+$"),
        re.compile(r"^/student/grades/\d+/recheck$"),
    ),
    "teacher": (
        re.compile(r"^/teacher/(?:home|assignments|rechecks|audit-logs)$"),
        re.compile(r"^/teacher/assignments/\d+/(?:grades|dashboard|students|knowledge-upload)$"),
        re.compile(r"^/teacher/assignments/\d+/students/\d+/exam-upload$"),
        re.compile(r"^/teacher/grades/\d+/modify$"),
    ),
    "admin": (
        re.compile(r"^/admin/(?:home|users|data|teaching|approvals|ai-status)$"),
    ),
}


class EvaError(RuntimeError):
    pass


class EvaSettings:
    def __init__(self):
        self.enabled = os.getenv("EVA_ENABLED", "1").lower() in {"1", "true", "yes", "on"}
        self.context_max_chars = _int_env("EVA_CONTEXT_MAX_CHARS", 6000)
        self.message_max_chars = _int_env("EVA_MESSAGE_MAX_CHARS", 500)
        self.max_tokens = _int_env("EVA_MAX_TOKENS", 800)
        self.rate_limit = _int_env("EVA_RATE_LIMIT_PER_MINUTE", 10)
        self.prompt_yaml = os.getenv("EVA_PROMPT_YAML", str(DEFAULT_EVA_PROMPT))
        self.history_compress_timeout = _float_env("EVA_HISTORY_COMPRESS_TIMEOUT", LLMLINGUA_WAIT_SECONDS)


class MockEvaService:
    call_type = "eva_chat_mock"

    def stream_messages(self, messages, max_tokens=None):
        text = "Eva 已收到问题。测试模式下我可以解释当前页面和操作流程，但不会执行任何数据修改。"
        yield from text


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


def enforce_rate_limit(user_id, limit):
    now = time.time()
    with RATE_LOCK:
        bucket = RATE_BUCKETS[user_id]
        while bucket and now - bucket[0] > 60:
            bucket.popleft()
        if len(bucket) >= limit:
            raise EvaError("请求过于频繁，请稍后再试。")
        bucket.append(now)


def navigation_suggestion(role, message):
    normalized = message.lower()
    if not any(token in normalized for token in ("去", "打开", "跳转", "进入", "带我")):
        return None
    for key, (label, endpoint, keywords) in NAVIGATION.get(role, {}).items():
        if any(keyword.lower() in normalized for keyword in keywords):
            return {"key": key, "label": label, "url": url_for(endpoint)}
    return None


def build_messages(user, message, history, current_path, request_id=None):
    settings = EvaSettings()
    prompt_pack = _read_prompt_pack(settings.prompt_yaml)
    role = user.role
    page_label, page_context, degraded = safe_page_context(user, current_path, request_id=request_id)
    sanitized_page_context = _sanitize_payload(page_context)
    safe_history = normalize_history(history)
    older_history = safe_history[-(RECENT_HISTORY_COUNT + COMPRESSIBLE_HISTORY_COUNT):-RECENT_HISTORY_COUNT]
    recent_history = safe_history[-RECENT_HISTORY_COUNT:]

    history_summary = compress_history(
        older_history,
        timeout=settings.history_compress_timeout,
    )
    page_budget = max(800, settings.context_max_chars - _messages_length(recent_history) - len(history_summary) - len(message) - 500)
    compact_page_context = compact_context(sanitized_page_context, page_budget)

    context_sections = [
        f"当前角色：{ROLE_LABELS.get(role, role)}",
        f"当前页面：{page_label}",
        "当前页面脱敏上下文：\n" + json.dumps(compact_page_context, ensure_ascii=False),
    ]
    if degraded:
        context_sections.append("上下文状态：部分页面数据暂不可用，请依据已有信息回答并避免推断。")
    if history_summary:
        context_sections.append("较早对话摘要：\n" + history_summary)

    messages = [
        {
            "role": "system",
            "content": prompt_pack["system"] + "\n" + prompt_pack["roles"].get(role, ""),
        },
        {"role": "user", "content": "\n\n".join(context_sections)},
    ]
    messages.extend(recent_history)
    messages.append({"role": "user", "content": message})
    messages = fit_message_budget(messages, settings.context_max_chars)
    return messages, _count_context_fields(sanitized_page_context)


def normalize_history(history):
    if not isinstance(history, list):
        return []
    rows = []
    for item in history[-(RECENT_HISTORY_COUNT + COMPRESSIBLE_HISTORY_COUNT):]:
        if not isinstance(item, dict) or item.get("role") not in {"user", "assistant"}:
            continue
        content = str(item.get("content", "")).strip()[:500]
        if content:
            rows.append({"role": item["role"], "content": content})
    return rows


def compress_history(history, timeout=LLMLINGUA_WAIT_SECONDS):
    if not history:
        return ""
    text = "\n".join(f"{item['role']}: {item['content']}" for item in history)
    if len(text) <= HISTORY_COMPRESS_THRESHOLD:
        return text
    if not _llmlingua_enabled():
        return deterministic_history_trim(history, HISTORY_SUMMARY_LIMIT)
    load_future = _ensure_compressor_future()
    try:
        compressor = load_future.result(timeout=max(0.05, timeout))
    except Exception:
        return deterministic_history_trim(history, HISTORY_SUMMARY_LIMIT)
    if compressor is None or not _ACTIVE_COMPRESSION_LOCK.acquire(blocking=False):
        return deterministic_history_trim(history, HISTORY_SUMMARY_LIMIT)
    try:
        future = _COMPRESS_EXECUTOR.submit(_compress_loaded_history, compressor, text)
    except Exception:
        _ACTIVE_COMPRESSION_LOCK.release()
        return deterministic_history_trim(history, HISTORY_SUMMARY_LIMIT)
    future.add_done_callback(lambda _future: _ACTIVE_COMPRESSION_LOCK.release())
    try:
        compressed = future.result(timeout=max(0.05, timeout))
    except Exception:
        return deterministic_history_trim(history, HISTORY_SUMMARY_LIMIT)
    return (compressed or deterministic_history_trim(history, HISTORY_SUMMARY_LIMIT))[:HISTORY_SUMMARY_LIMIT]


def _llmlingua_enabled():
    return os.getenv("LLMLINGUA_ENABLED", "1").strip().lower() in {"1", "true", "yes", "on"}


def _ensure_compressor_future():
    global _COMPRESSOR_FUTURE
    with _COMPRESSOR_LOCK:
        if _COMPRESSOR_FUTURE is None:
            _COMPRESSOR_FUTURE = _COMPRESS_EXECUTOR.submit(_load_compressor)
        return _COMPRESSOR_FUTURE


def _load_compressor():
    global _COMPRESSOR, _COMPRESSOR_LOAD_FAILED
    if _COMPRESSOR_LOAD_FAILED:
        return None
    try:
        if _COMPRESSOR is None:
            from llmlingua import PromptCompressor  # type: ignore

            model_name = os.getenv(
                "LLMLINGUA_MODEL_NAME",
                "microsoft/llmlingua-2-xlm-roberta-large-meetingbank",
            ).strip()
            _COMPRESSOR = PromptCompressor(model_name=model_name)
        return _COMPRESSOR
    except Exception:
        _COMPRESSOR_LOAD_FAILED = True
        return None


def _compress_loaded_history(compressor, text):
    try:
        result = compressor.compress_prompt(
            text,
            rate=_float_env("LLMLINGUA_COMPRESS_RATE", 0.65),
            force_tokens=["user:", "assistant:", "成绩", "课程", "班级", "绩点", "复核"],
        )
        return result.get("compressed_prompt") if isinstance(result, dict) else str(result)
    except Exception:
        return None


def prewarm_history_compressor():
    if _llmlingua_enabled():
        _ensure_compressor_future()


def deterministic_history_trim(history, limit):
    kept = []
    for item in reversed(history):
        line = f"{item['role']}: {item['content']}"
        candidate = "\n".join([line, *reversed(kept)])
        if len(candidate) > limit:
            if not kept:
                return line[-limit:]
            break
        kept.append(line)
    return "\n".join(reversed(kept))


def compact_context(value, char_budget):
    compacted = _compact_value(value)
    encoded = json.dumps(compacted, ensure_ascii=False)
    if len(encoded) <= char_budget:
        return compacted
    if isinstance(compacted, dict):
        reduced = {}
        for key, item in compacted.items():
            candidate = dict(reduced)
            candidate[key] = item
            if len(json.dumps(candidate, ensure_ascii=False)) > char_budget:
                reduced["_truncated"] = True
                break
            reduced[key] = item
        return reduced
    return {"summary": encoded[: max(0, char_budget - 40)], "_truncated": True}


def _compact_value(value):
    if isinstance(value, dict):
        return {key: _compact_value(item) for key, item in value.items()}
    if isinstance(value, list):
        items = [_compact_value(item) for item in value[:PAGE_LIST_LIMIT]]
        if len(value) > PAGE_LIST_LIMIT:
            items.append({"_omitted_count": len(value) - PAGE_LIST_LIMIT, "_total_count": len(value)})
        return items
    return value


def fit_message_budget(messages, budget):
    system = messages[0]
    current = messages[-1]
    context = dict(messages[1])
    recent = [dict(item) for item in messages[2:-1]]
    available = max(0, budget - len(current["content"]))

    kept_recent = []
    for item in reversed(recent):
        if len(item["content"]) <= available:
            kept_recent.append(item)
            available -= len(item["content"])
    kept_recent.reverse()
    if len(context["content"]) > available:
        context["content"] = context["content"][:available]
    return [system, context, *kept_recent, current]


def _messages_length(messages):
    return sum(len(item.get("content", "")) for item in messages)


def _count_context_fields(value):
    if isinstance(value, dict):
        return len(value) + sum(_count_context_fields(item) for item in value.values())
    if isinstance(value, list):
        return sum(_count_context_fields(item) for item in value)
    return 0


def safe_page_context(user, current_path, request_id=None):
    path = validate_current_path(user.role, current_path)
    fallback_label = {"student": "学业档案", "teacher": "授课档案", "admin": "系统总览"}.get(user.role, "系统页面")
    try:
        label, context = build_page_context(user, path)
        return label, context or {"status": "当前暂无可用数据。"}, False
    except Exception as exc:
        current_app.logger.warning("Eva page context degraded for %s: %s", path, exc)
        if request_id:
            try:
                write_eva_log("context_degraded", 0, f"{type(exc).__name__}:{exc}", request_id=request_id)
            except Exception:
                current_app.logger.exception("Eva context degradation log failed")
        return fallback_label, {"status": "当前页面基础信息可用，详细数据暂不可用。"}, True


def validate_current_path(role, current_path):
    path = current_path if isinstance(current_path, str) else ""
    path = path.split("?", 1)[0]
    if any(pattern.fullmatch(path) for pattern in ROLE_PATHS.get(role, ())):
        return path
    return f"/{role}/home"


def build_page_context(user, current_path):
    if user.role == "student":
        return _student_context(user, current_path)
    if user.role == "teacher":
        return _teacher_context(user, current_path)
    return _admin_context(current_path)


def _student_context(user, path):
    student = Student.query.filter_by(user_id=user.user_id).first()
    if not student:
        return "学生页面", {"status": "未找到学生档案。"}
    if path == "/student/dashboard":
        return "绩点看板", student_dashboard_context(student).get("data", {})
    match = re.fullmatch(r"/student/grades/(\d+)(?:/recheck)?", path)
    if match:
        grade = Grade.query.filter_by(grade_id=int(match.group(1)), student_id=student.student_id).first()
        if grade:
            grade, template = get_student_published_grade(grade.grade_id, student)
            return "单科成绩详情", student_grade_detail_context(grade, template).get("data", {})
        return "课程成绩", {"status": "当前成绩记录不存在或无权查看。"}
    if path.startswith("/student/grades"):
        count = Grade.query.filter_by(student_id=student.student_id, grade_status="published_open").count()
        return "课程成绩", {"published_grade_count": count}
    if path.startswith("/student/rechecks"):
        return "复核记录", {"status": "可查看本人提交的成绩复核记录。"}
    return "学业档案", student_home_context(student).get("data", {})


def _teacher_context(user, path):
    teacher = get_teacher_for_user(user.user_id)
    if not teacher:
        return "教师页面", {"status": "未找到教师档案。"}
    match = re.search(r"/teacher/assignments/(\d+)", path)
    if match:
        assignment = TeachingAssignment.query.filter_by(
            assignment_id=int(match.group(1)),
            teacher_id=teacher.teacher_id,
        ).first()
        if assignment:
            return "授课任务", teacher_dashboard_context(assignment).get("data", {})
        return "授课任务", {"status": "当前授课任务不存在或无权查看。"}
    assignments = TeachingAssignment.query.filter_by(teacher_id=teacher.teacher_id).all()
    return "授课档案", {
        "assignment_count": len(assignments),
        "courses": [
            {
                "course_name": item.course.course_name,
                "class_size": len(item.class_.students),
                "semester": item.semester.semester_name,
            }
            for item in assignments[:12]
        ],
    }


def _admin_context(path):
    label = "系统总览"
    if path.startswith("/admin/users"):
        label = "用户权限"
    elif path.startswith("/admin/data"):
        label = "数据档案"
    elif path.startswith("/admin/teaching"):
        label = "教学配置"
    elif path.startswith("/admin/approvals"):
        label = "审批日志"
    elif path.startswith("/admin/ai-status"):
        label = "AI 状态"
    return label, admin_home_stats()


def eva_stream_service():
    if current_app.config.get("TESTING"):
        return MockEvaService()
    return RealAiService(AiSettings.from_env())


def write_eva_log(status, field_count, failure_reason=None, request_id=None):
    db.session.add(
        AICallLog(
            call_type="eva_chat",
            report_type="eva_chat",
            status=status,
            failure_reason=_sanitize_failure_reason(failure_reason),
            field_count=field_count,
            retry_count=0,
            task_id=request_id or uuid.uuid4().hex,
        )
    )
    db.session.commit()


def _sanitize_failure_reason(reason):
    text = str(reason or "")
    text = re.sub(r"(?i)(authorization|api[_ -]?key|bearer)\s*[:=]?\s*\S+", r"\1=<redacted>", text)
    text = re.sub(r"\bsk-[A-Za-z0-9_-]{8,}\b", "<redacted-key>", text)
    return text[:255] or None
