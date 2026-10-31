from datetime import datetime, timedelta

from sqlalchemy import or_

from app.extensions import db
from app.models import Admin, AuditLog, Grade, GradeModifyRequest, RecheckRequest, Student
from app.services.grade_service import (
    COMPONENTS,
    GRADE_STATUS_PUBLISHED_OPEN,
    GradeServiceError,
    active_components,
    calculate_total_and_point,
    get_active_template,
    parse_score,
    publish_grades,
)
from app.utils.audit import write_audit_log
from app.utils.display import IMPORTANT_TEACHER_OPERATIONS


RECHECK_WINDOW_DAYS = 7
TEMP_PERMISSION_HOURS = 24
MAX_MODIFY_COUNT = 3

RECHECK_RESULTS = {
    "no_change": "无需修改",
    "need_modify": "需要修改",
    "invalid": "申请无效 / 理由不足",
}


class ReviewServiceError(ValueError):
    pass


def _now():
    return datetime.utcnow()


def _reason(text, label):
    value = (text or "").strip()
    if len(value) < 10 or len(value) > 300:
        raise ReviewServiceError(f"{label}必须为 10-300 字。")
    return value


def _within_window(grade):
    if not grade or not grade.published_at:
        return False
    return _now() <= grade.published_at + timedelta(days=RECHECK_WINDOW_DAYS)


def _template_items(template):
    items = [
        {"key": field, "label": label}
        for field, _weight_field, label, _weight in active_components(template)
    ]
    items.append({"key": "total_score", "label": "总评成绩"})
    return items


def recheck_state(grade, student):
    if not grade or grade.student_id != student.student_id:
        return "unavailable"
    existing = RecheckRequest.query.filter_by(
        grade_id=grade.grade_id,
        student_id=student.student_id,
    ).first()
    if existing:
        return "applied"
    if not _within_window(grade):
        return "expired"
    return "available"


def recheck_form_context(grade, student):
    if grade.student_id != student.student_id:
        raise ReviewServiceError("无权申请该成绩复核。")
    template = get_active_template(grade.assignment.course_id)
    return {
        "grade": grade,
        "template": template,
        "items": _template_items(template),
        "state": recheck_state(grade, student),
    }


def submit_recheck(grade, student, form_data):
    context = recheck_form_context(grade, student)
    if context["state"] == "applied":
        raise ReviewServiceError("该成绩已提交复核申请。")
    if context["state"] == "expired":
        raise ReviewServiceError("复核申请已超过 7 天窗口期。")
    allowed = {item["key"] for item in context["items"]}
    requested_items = [item for item in form_data.getlist("requested_items") if item in allowed]
    if not requested_items:
        raise ReviewServiceError("请至少选择一个复核项目。")
    reason = _reason(form_data.get("reason"), "复核理由")
    recheck = RecheckRequest(
        grade_id=grade.grade_id,
        student_id=student.student_id,
        requested_items=requested_items,
        reason=reason,
        status="pending",
    )
    db.session.add(recheck)
    write_audit_log(
        "student_submit_recheck",
        "success",
        "提交成绩复核",
        object_type="Grade",
        object_id=str(grade.grade_id),
        user=student.user,
        new_value={"requested_items": requested_items, "reason": reason},
    )
    db.session.commit()
    return recheck


def student_recheck_rows(student):
    return (
        RecheckRequest.query.filter_by(student_id=student.student_id)
        .order_by(RecheckRequest.created_at.desc(), RecheckRequest.recheck_id.desc())
        .all()
    )


def teacher_recheck_rows(teacher, args):
    query = RecheckRequest.query.join(Grade).filter(
        Grade.assignment.has(teacher_id=teacher.teacher_id)
    )
    status = (args.get("status") or "").strip()
    if status:
        query = query.filter(RecheckRequest.status == status)
    course = (args.get("course") or "").strip()
    if course:
        query = query.filter(Grade.assignment.has(course_id=int(course)))
    class_id = (args.get("class_id") or "").strip()
    if class_id:
        query = query.filter(Grade.assignment.has(class_id=int(class_id)))
    keyword = (args.get("keyword") or "").strip()
    if keyword:
        query = query.filter(
            Grade.student.has(
                or_(
                    Student.name.like(f"%{keyword}%"),
                    Student.student_no.like(f"%{keyword}%"),
                )
            )
        )
    return query.order_by(RecheckRequest.created_at.desc(), RecheckRequest.recheck_id.desc()).all()


def _teacher_grade(grade_id, teacher):
    grade = Grade.query.filter_by(grade_id=grade_id, grade_status=GRADE_STATUS_PUBLISHED_OPEN).first()
    if not grade or grade.assignment.teacher_id != teacher.teacher_id:
        raise ReviewServiceError("无权访问该成绩。")
    return grade


def handle_recheck(recheck_id, teacher, result, comment):
    recheck = RecheckRequest.query.filter_by(recheck_id=recheck_id).first()
    if not recheck or recheck.grade.assignment.teacher_id != teacher.teacher_id:
        raise ReviewServiceError("无权处理该复核申请。")
    if recheck.status != "pending":
        raise ReviewServiceError("该复核申请已处理。")
    if result not in RECHECK_RESULTS:
        raise ReviewServiceError("复核处理结果无效。")
    comment = (comment or "").strip()
    if len(comment) > 300:
        raise ReviewServiceError("处理意见不能超过 300 字。")
    recheck.status = "handled"
    recheck.teacher_result = result
    recheck.teacher_comment = comment
    recheck.handled_at = _now()
    write_audit_log(
        "teacher_handle_recheck",
        "success",
        RECHECK_RESULTS[result],
        object_type="RecheckRequest",
        object_id=str(recheck.recheck_id),
        user=teacher.user,
        old_value={"status": "pending"},
        new_value={"status": "handled", "teacher_result": result, "teacher_comment": comment},
    )
    db.session.commit()
    return recheck


def _has_temp_permission(grade, teacher):
    request = (
        GradeModifyRequest.query.filter_by(
            grade_id=grade.grade_id,
            teacher_id=teacher.teacher_id,
            status="approved",
            used_at=None,
        )
        .order_by(GradeModifyRequest.approved_at.desc())
        .first()
    )
    if request and request.temporary_permission_expires_at and request.temporary_permission_expires_at >= _now():
        return request
    return None


def modification_context(grade_id, teacher):
    grade = _teacher_grade(grade_id, teacher)
    template = get_active_template(grade.assignment.course_id)
    temp_request = _has_temp_permission(grade, teacher)
    can_modify = _within_window(grade) or temp_request is not None
    return {
        "grade": grade,
        "template": template,
        "components": active_components(template),
        "within_window": _within_window(grade),
        "temp_request": temp_request,
        "can_modify": can_modify,
        "max_modify_count": MAX_MODIFY_COUNT,
    }


def submit_pending_modification(grade_id, teacher, form_data):
    context = modification_context(grade_id, teacher)
    grade = context["grade"]
    if not context["can_modify"]:
        raise ReviewServiceError("窗口期外修改需要管理员审批。")
    if grade.modify_count >= MAX_MODIFY_COUNT:
        raise ReviewServiceError("该成绩修改次数已达到 3 次上限。")
    reason = _reason(form_data.get("reason"), "修改理由")
    scores = {}
    for score_field, weight_field, _label in COMPONENTS:
        if getattr(context["template"], weight_field) <= 0:
            scores[score_field] = None
            continue
        score = parse_score(form_data.get(score_field))
        if score is None:
            raise ReviewServiceError("所有启用分项成绩都必须填写。")
        scores[score_field] = score
    total_score, grade_point = calculate_total_and_point(scores, context["template"])
    old_value = {
        "regular_score": grade.regular_score,
        "experiment_score": grade.experiment_score,
        "midterm_score": grade.midterm_score,
        "final_score": grade.final_score,
        "total_score": grade.total_score,
        "grade_point": str(grade.grade_point) if grade.grade_point is not None else None,
        "modify_count": grade.modify_count,
    }
    grade.pending_regular_score = scores["regular_score"]
    grade.pending_experiment_score = scores["experiment_score"]
    grade.pending_midterm_score = scores["midterm_score"]
    grade.pending_final_score = scores["final_score"]
    grade.pending_total_score = total_score
    grade.pending_grade_point = grade_point
    grade.pending_modify_reason = reason
    grade.modify_count += 1
    grade.last_modified_at = _now()
    if context["temp_request"]:
        context["temp_request"].used_at = grade.last_modified_at
        context["temp_request"].status = "used"
    new_value = {
        "pending_regular_score": grade.pending_regular_score,
        "pending_experiment_score": grade.pending_experiment_score,
        "pending_midterm_score": grade.pending_midterm_score,
        "pending_final_score": grade.pending_final_score,
        "pending_total_score": grade.pending_total_score,
        "pending_grade_point": str(grade.pending_grade_point),
        "modify_count": grade.modify_count,
    }
    write_audit_log(
        "teacher_modify_grade",
        "success",
        "提交待重发成绩修改",
        object_type="Grade",
        object_id=str(grade.grade_id),
        user=teacher.user,
        old_value=old_value,
        new_value=new_value,
    )
    db.session.commit()
    return grade


def submit_modify_request(grade_id, teacher, reason):
    grade = _teacher_grade(grade_id, teacher)
    if _within_window(grade):
        raise ReviewServiceError("窗口期内无需提交管理员审批。")
    if grade.modify_count >= MAX_MODIFY_COUNT:
        raise ReviewServiceError("该成绩修改次数已达到 3 次上限。")
    reason = _reason(reason, "修改理由")
    existing = GradeModifyRequest.query.filter_by(
        grade_id=grade.grade_id,
        teacher_id=teacher.teacher_id,
        status="pending",
    ).first()
    if existing:
        raise ReviewServiceError("该成绩已有待审批修改申请。")
    request = GradeModifyRequest(
        grade_id=grade.grade_id,
        teacher_id=teacher.teacher_id,
        reason=reason,
        status="pending",
        requested_at=_now(),
    )
    db.session.add(request)
    write_audit_log(
        "teacher_request_grade_modify",
        "success",
        "提交窗口期外成绩修改申请",
        object_type="Grade",
        object_id=str(grade.grade_id),
        user=teacher.user,
        new_value={"reason": reason},
    )
    db.session.commit()
    return request


def republish_assignment(assignment, teacher):
    pending = Grade.query.filter(
        Grade.assignment_id == assignment.assignment_id,
        Grade.pending_total_score.isnot(None),
    ).all()
    if not pending:
        raise ReviewServiceError("没有待重新发布的成绩修改。")
    for grade in pending:
        grade.regular_score = grade.pending_regular_score
        grade.experiment_score = grade.pending_experiment_score
        grade.midterm_score = grade.pending_midterm_score
        grade.final_score = grade.pending_final_score
        grade.total_score = grade.pending_total_score
        grade.grade_point = grade.pending_grade_point
        grade.pending_regular_score = None
        grade.pending_experiment_score = None
        grade.pending_midterm_score = None
        grade.pending_final_score = None
        grade.pending_total_score = None
        grade.pending_grade_point = None
        grade.pending_modify_reason = None
    write_audit_log(
        "teacher_republish_grades",
        "success",
        "重新发布修改后成绩",
        object_type="TeachingAssignment",
        object_id=str(assignment.assignment_id),
        user=teacher.user,
        new_value={"changed_grades": [grade.grade_id for grade in pending]},
    )
    db.session.flush()
    return publish_grades(assignment, teacher, allow_republish=True)


def approval_rows():
    return GradeModifyRequest.query.order_by(
        GradeModifyRequest.requested_at.desc(),
        GradeModifyRequest.modify_request_id.desc(),
    ).all()


def approve_modify_request(modify_request_id, admin_user):
    admin = Admin.query.filter_by(user_id=admin_user.user_id).first()
    request = db.session.get(GradeModifyRequest, modify_request_id)
    if not request:
        raise ReviewServiceError("修改申请不存在。")
    if request.status != "pending":
        raise ReviewServiceError("该修改申请已审批。")
    request.status = "approved"
    request.approved_by_admin_id = admin.admin_id if admin else None
    request.approved_at = _now()
    request.temporary_permission_expires_at = request.approved_at + timedelta(hours=TEMP_PERMISSION_HOURS)
    write_audit_log(
        "admin_approve_grade_modify",
        "success",
        "审批通过窗口期外成绩修改申请",
        object_type="GradeModifyRequest",
        object_id=str(request.modify_request_id),
        user=admin_user,
        new_value={"status": "approved", "expires_at": request.temporary_permission_expires_at.isoformat()},
    )
    db.session.commit()
    return request


def reject_modify_request(modify_request_id, admin_user):
    request = db.session.get(GradeModifyRequest, modify_request_id)
    if not request:
        raise ReviewServiceError("修改申请不存在。")
    if request.status != "pending":
        raise ReviewServiceError("该修改申请已审批。")
    request.status = "rejected"
    write_audit_log(
        "admin_reject_grade_modify",
        "success",
        "审批拒绝窗口期外成绩修改申请",
        object_type="GradeModifyRequest",
        object_id=str(request.modify_request_id),
        user=admin_user,
        new_value={"status": "rejected"},
    )
    db.session.commit()
    return request


def admin_audit_rows(args):
    query = AuditLog.query
    username = (args.get("username") or "").strip()
    if username:
        query = query.filter(AuditLog.username.like(f"%{username}%"))
    role = (args.get("role") or "").strip()
    if role:
        query = query.filter(AuditLog.role == role)
    operation_type = (args.get("operation_type") or "").strip()
    if operation_type:
        query = query.filter(AuditLog.operation_type.like(f"%{operation_type}%"))
    object_type = (args.get("object_type") or "").strip()
    if object_type:
        query = query.filter(AuditLog.object_type == object_type)
    return query.order_by(AuditLog.created_at.desc(), AuditLog.audit_log_id.desc()).limit(200).all()


def teacher_audit_rows(teacher):
    assignment_ids = [item.assignment_id for item in teacher.teaching_assignments]
    grade_ids = [
        grade.grade_id
        for grade in Grade.query.filter(Grade.assignment_id.in_(assignment_ids)).all()
    ] if assignment_ids else []
    object_ids = {str(value) for value in assignment_ids + grade_ids}
    return (
        AuditLog.query.filter(
            or_(
                AuditLog.username == teacher.user.username,
                AuditLog.object_id.in_(object_ids),
            )
        )
        .filter(AuditLog.operation_type.in_(IMPORTANT_TEACHER_OPERATIONS))
        .order_by(AuditLog.created_at.desc(), AuditLog.audit_log_id.desc())
        .limit(100)
        .all()
    )
