import json
import uuid

from flask import Blueprint, Response, current_app, request, stream_with_context
from flask_login import current_user

from app.services.ai_service import AiProviderError, AiServiceError
from app.services.eva_service import (
    EvaError,
    EvaSettings,
    build_messages,
    enforce_rate_limit,
    eva_stream_service,
    navigation_suggestion,
    write_eva_log,
)


eva_bp = Blueprint("eva", __name__, url_prefix="/ai/eva")


def _event(name, payload):
    return f"event: {name}\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n"


@eva_bp.post("/stream")
def stream():
    request_id = uuid.uuid4().hex
    if not current_user.is_authenticated:
        return {"error": "请先登录。"}, 401
    settings = EvaSettings()
    if not settings.enabled:
        return {"error": "Eva 当前未启用。"}, 503
    data = request.get_json(silent=True) or {}
    message = str(data.get("message", "")).strip()
    if not message:
        return {"error": "请输入问题。"}, 400
    if len(message) > settings.message_max_chars:
        return {"error": f"单条问题不能超过 {settings.message_max_chars} 字。"}, 400
    try:
        enforce_rate_limit(current_user.user_id, settings.rate_limit)
        messages, field_count = build_messages(
            current_user,
            message,
            data.get("history", []),
            data.get("current_path", "/"),
            request_id=request_id,
        )
    except EvaError as exc:
        return {"error": str(exc)}, 429
    except Exception as exc:
        current_app.logger.warning("Eva context fallback [%s]: %s", request_id, exc)
        write_eva_log(
            "context_degraded",
            0,
            f"{type(exc).__name__}:{exc}",
            request_id=request_id,
        )
        field_count = 0
        messages = [
            {
                "role": "system",
                "content": "你是成绩管理系统中的只读辅助 AI Eva。请使用中文解释操作流程，不修改系统数据。",
            },
            {
                "role": "user",
                "content": f"当前角色：{current_user.role}\n页面详细数据暂不可用，请仅回答通用操作流程。",
            },
            {"role": "user", "content": message},
        ]
    navigation = navigation_suggestion(current_user.role, message)
    service = eva_stream_service()

    @stream_with_context
    def generate():
        yield _event("meta", {"assistant": "Eva", "role": current_user.role, "request_id": request_id})
        if navigation:
            yield _event("navigation", navigation)
        try:
            for delta in service.stream_messages(messages, max_tokens=settings.max_tokens):
                yield _event("delta", {"text": delta})
            write_eva_log("success", field_count, request_id=request_id)
            yield _event("done", {"ok": True, "request_id": request_id})
        except Exception as exc:
            code, public_message = _public_error(exc)
            provider_request_id = getattr(exc, "request_id", None)
            detail = f"{type(exc).__name__}:{code}:{exc}"
            if provider_request_id:
                detail += f":provider_request_id={provider_request_id}"
            current_app.logger.warning("Eva stream failed [%s]: %s", request_id, detail)
            write_eva_log("failed", field_count, detail, request_id=request_id)
            yield _event(
                "error",
                {"code": code, "message": public_message, "request_id": request_id},
            )

    return Response(
        generate(),
        content_type="text/event-stream; charset=utf-8",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


def _public_error(exc):
    code = getattr(exc, "code", "stream_error")
    messages = {
        "rate_limited": "AI 服务请求较多，请稍后再试。",
        "timeout": "AI 服务响应超时，请稍后重试。",
        "invalid_request": "AI 服务暂时无法处理该请求。",
        "provider_auth": "AI 服务配置异常，请联系管理员。",
        "provider_unavailable": "AI 服务暂时不可用，请稍后重试。",
        "empty_response": "AI 服务未返回有效内容，请重新提问。",
        "truncated_response": "回答达到长度限制，内容未完整生成，请缩小问题范围后重试。",
        "network_error": "当前无法连接 AI 服务，请稍后重试。",
    }
    if isinstance(exc, AiProviderError):
        return code, messages.get(code, "Eva 暂时无法回答，请稍后再试。")
    if isinstance(exc, AiServiceError):
        return "service_error", "Eva 暂时无法回答，请稍后再试。"
    return "stream_error", "Eva 回答过程中出现异常，请稍后重试。"
