from flask import request
from flask_login import current_user

from app.extensions import db
from app.models import AuditLog


def write_audit_log(operation_type, result, message=None, user=None, **kwargs):
    actor = user
    if actor is None and current_user.is_authenticated:
        actor = current_user

    log = AuditLog(
        user_id=actor.user_id if actor else None,
        username=actor.username if actor else kwargs.pop("username", None),
        role=actor.role if actor else kwargs.pop("role", None),
        operation_type=operation_type,
        result=result,
        message=message,
        ip_address=request.remote_addr if request else None,
        **kwargs,
    )
    db.session.add(log)
