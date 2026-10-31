from flask import Blueprint, flash, redirect, render_template, request, send_file, url_for
from flask_login import current_user

from app.models import Grade, RecheckRequest, TeachingAssignment, Teacher
from app.services.grade_service import (
    GradeServiceError,
    assignment_publish_status,
    build_rows,
    get_assignment_for_teacher,
    get_teacher_for_user,
    publish_grades,
    save_grade_drafts,
)
from app.services.snapshot_service import teacher_dashboard_context, teacher_score_rows
from app.services.review_service import (
    RECHECK_RESULTS,
    ReviewServiceError,
    handle_recheck,
    modification_context,
    republish_assignment,
    submit_modify_request,
    submit_pending_modification,
    teacher_audit_rows,
    teacher_recheck_rows,
)
from app.services.phase6_service import (
    Phase6Error,
    error_report_path,
    export_grades,
    grade_import_template,
    import_grades,
)
from app.services.exam_analysis_service import (
    ExamAnalysisError,
    exam_upload_rows,
    get_exam_upload_target,
    upload_student_exam,
)
from app.utils.decorators import teacher_required


teacher_bp = Blueprint("teacher", __name__, url_prefix="/teacher")


@teacher_bp.route("/home")
@teacher_required
def home():
    teacher = get_teacher_for_user(current_user.user_id)
    assignments = (
        TeachingAssignment.query.filter_by(teacher_id=teacher.teacher_id).all()
        if teacher
        else []
    )
    assignment_ids = [item.assignment_id for item in assignments]
    grade_count = 0
    published_grade_count = 0
    pending_recheck_count = 0
    if assignment_ids:
        grade_count = Grade.query.filter(Grade.assignment_id.in_(assignment_ids)).count()
        published_grade_count = Grade.query.filter(
            Grade.assignment_id.in_(assignment_ids),
            Grade.grade_status.like("published%"),
        ).count()
        pending_recheck_count = (
            RecheckRequest.query.join(Grade)
            .filter(
                Grade.assignment_id.in_(assignment_ids),
                RecheckRequest.status == "pending",
            )
            .count()
        )
    return render_template(
        "teacher/home.html",
        teacher=teacher,
        assignment_count=len(assignments),
        recent_assignments=sorted(
            assignments,
            key=lambda item: (item.semester_id, item.assignment_id),
            reverse=True,
        )[:4],
        grade_count=grade_count,
        published_grade_count=published_grade_count,
        pending_recheck_count=pending_recheck_count,
    )


@teacher_bp.route("/assignments")
@teacher_required
def assignments():
    teacher = get_teacher_for_user(current_user.user_id)
    tasks = []
    if teacher:
        tasks = (
            TeachingAssignment.query.filter_by(teacher_id=teacher.teacher_id)
            .order_by(TeachingAssignment.semester_id, TeachingAssignment.course_id)
            .all()
        )
    assignment_statuses = {
        item.assignment_id: assignment_publish_status(item) for item in tasks
    }
    return render_template(
        "teacher/assignments.html",
        assignments=tasks,
        assignment_statuses=assignment_statuses,
    )


@teacher_bp.route("/assignments/<int:assignment_id>/grades")
@teacher_required
def grades(assignment_id):
    teacher = get_teacher_for_user(current_user.user_id)
    try:
        assignment = get_assignment_for_teacher(assignment_id, teacher)
        template, rows = build_rows(assignment)
        publish_status = assignment_publish_status(assignment)
    except GradeServiceError as exc:
        flash(str(exc), "error")
        return redirect(url_for("teacher.assignments"))
    return render_template(
        "teacher/grade_entry.html",
        assignment=assignment,
        template=template,
        rows=rows,
        publish_status=publish_status,
    )


@teacher_bp.post("/assignments/<int:assignment_id>/grades/save")
@teacher_required
def save_grades(assignment_id):
    teacher = get_teacher_for_user(current_user.user_id)
    try:
        assignment = get_assignment_for_teacher(assignment_id, teacher)
        changed = save_grade_drafts(assignment, request.form, teacher)
        flash(f"已保存 {changed} 条成绩草稿。", "success")
    except GradeServiceError as exc:
        flash(str(exc), "error")
    return redirect(url_for("teacher.grades", assignment_id=assignment_id))


@teacher_bp.route("/assignments/<int:assignment_id>/grades/import-template")
@teacher_required
def download_grade_import_template(assignment_id):
    teacher = get_teacher_for_user(current_user.user_id)
    try:
        assignment = get_assignment_for_teacher(assignment_id, teacher)
        stream = grade_import_template(assignment)
    except (GradeServiceError, Phase6Error) as exc:
        flash(str(exc), "error")
        return redirect(url_for("teacher.grades", assignment_id=assignment_id))
    return send_file(stream, as_attachment=True, download_name=f"{assignment.course.course_code}_成绩导入模板.xlsx", mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")


@teacher_bp.post("/assignments/<int:assignment_id>/grades/import")
@teacher_required
def import_assignment_grades(assignment_id):
    teacher = get_teacher_for_user(current_user.user_id)
    try:
        assignment = get_assignment_for_teacher(assignment_id, teacher)
        result = import_grades(assignment, request.files.get("grade_file"), request.form.get("mode", "overwrite"), teacher)
        if result["ok"]:
            flash(f"已导入 {result['count']} 条成绩草稿。", "success")
        else:
            flash("导入失败，整表已拒绝，请下载错误报告。", "error")
            return redirect(url_for("teacher.download_grade_import_errors", assignment_id=assignment_id, token=result["token"]))
    except (GradeServiceError, Phase6Error) as exc:
        flash(str(exc), "error")
    return redirect(url_for("teacher.grades", assignment_id=assignment_id))


@teacher_bp.route("/assignments/<int:assignment_id>/grades/import-errors/<token>")
@teacher_required
def download_grade_import_errors(assignment_id, token):
    get_assignment_for_teacher(assignment_id, get_teacher_for_user(current_user.user_id))
    path = error_report_path(token)
    return send_file(path, as_attachment=True, download_name="成绩导入错误报告.xlsx", mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")


@teacher_bp.route("/assignments/<int:assignment_id>/grades/export")
@teacher_required
def export_assignment_grades(assignment_id):
    teacher = get_teacher_for_user(current_user.user_id)
    try:
        assignment = get_assignment_for_teacher(assignment_id, teacher)
        stream = export_grades(assignment, teacher)
    except (GradeServiceError, Phase6Error) as exc:
        flash(str(exc), "error")
        return redirect(url_for("teacher.assignment_students", assignment_id=assignment_id))
    return send_file(stream, as_attachment=True, download_name=f"{assignment.course.course_code}_正式成绩.xlsx", mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")


@teacher_bp.post("/assignments/<int:assignment_id>/grades/publish")
@teacher_required
def publish_assignment_grades(assignment_id):
    teacher = get_teacher_for_user(current_user.user_id)
    try:
        assignment = get_assignment_for_teacher(assignment_id, teacher)
        publish_grades(assignment, teacher)
        flash("成绩已发布，学生端现在可查看正式成绩。", "success")
    except GradeServiceError as exc:
        flash(str(exc), "error")
    return redirect(url_for("teacher.grades", assignment_id=assignment_id))


@teacher_bp.post("/assignments/<int:assignment_id>/republish")
@teacher_required
def republish_assignment_grades(assignment_id):
    teacher = get_teacher_for_user(current_user.user_id)
    try:
        assignment = get_assignment_for_teacher(assignment_id, teacher)
        republish_assignment(assignment, teacher)
        flash("修改后成绩已重新发布，快照和 AI 报告已更新。", "success")
    except (GradeServiceError, ReviewServiceError) as exc:
        flash(str(exc), "error")
    return redirect(url_for("teacher.assignment_students", assignment_id=assignment_id))


@teacher_bp.route("/assignments/<int:assignment_id>/dashboard")
@teacher_required
def assignment_dashboard(assignment_id):
    teacher = get_teacher_for_user(current_user.user_id)
    try:
        assignment = get_assignment_for_teacher(assignment_id, teacher)
    except GradeServiceError as exc:
        flash(str(exc), "error")
        return redirect(url_for("teacher.assignments"))
    context = teacher_dashboard_context(assignment)
    return render_template("teacher/dashboard.html", **context)


@teacher_bp.route("/assignments/<int:assignment_id>/students")
@teacher_required
def assignment_students(assignment_id):
    teacher = get_teacher_for_user(current_user.user_id)
    try:
        assignment = get_assignment_for_teacher(assignment_id, teacher)
    except GradeServiceError as exc:
        flash(str(exc), "error")
        return redirect(url_for("teacher.assignments"))
    return render_template(
        "teacher/student_scores.html",
        assignment=assignment,
        grades=teacher_score_rows(assignment),
    )


@teacher_bp.route("/assignments/<int:assignment_id>/knowledge-upload")
@teacher_required
def knowledge_upload(assignment_id):
    teacher = get_teacher_for_user(current_user.user_id)
    try:
        assignment = get_assignment_for_teacher(assignment_id, teacher)
        rows = exam_upload_rows(assignment)
    except (GradeServiceError, ExamAnalysisError) as exc:
        flash(str(exc), "error")
        return redirect(url_for("teacher.assignments"))
    return render_template(
        "teacher/knowledge_upload.html",
        assignment=assignment,
        rows=rows,
    )


@teacher_bp.route(
    "/assignments/<int:assignment_id>/students/<int:student_id>/exam-upload",
    methods=["GET", "POST"],
)
@teacher_required
def student_exam_upload(assignment_id, student_id):
    teacher = get_teacher_for_user(current_user.user_id)
    try:
        assignment = get_assignment_for_teacher(assignment_id, teacher)
        student, grade = get_exam_upload_target(assignment, student_id)
        if request.method == "POST":
            count = upload_student_exam(
                assignment,
                student,
                grade,
                request.files.get("exam_file"),
                teacher,
            )
            flash(
                f"{student.name}的试卷已解析，生成 {count} 条知识点错误记录，原始文件已删除。",
                "success",
            )
            return redirect(
                url_for("teacher.knowledge_upload", assignment_id=assignment_id)
            )
    except (GradeServiceError, ExamAnalysisError) as exc:
        flash(str(exc), "error")
        return redirect(url_for("teacher.knowledge_upload", assignment_id=assignment_id))
    return render_template(
        "teacher/student_exam_upload.html",
        assignment=assignment,
        student=student,
        grade=grade,
    )


@teacher_bp.route("/rechecks")
@teacher_required
def rechecks():
    teacher = get_teacher_for_user(current_user.user_id)
    rows = teacher_recheck_rows(teacher, request.args) if teacher else []
    assignments = (
        TeachingAssignment.query.filter_by(teacher_id=teacher.teacher_id).all()
        if teacher
        else []
    )
    return render_template(
        "teacher/rechecks.html",
        rows=rows,
        assignments=assignments,
        results=RECHECK_RESULTS,
    )


@teacher_bp.post("/rechecks/<int:recheck_id>/handle")
@teacher_required
def handle_recheck_request(recheck_id):
    teacher = get_teacher_for_user(current_user.user_id)
    try:
        recheck = handle_recheck(
            recheck_id,
            teacher,
            request.form.get("teacher_result"),
            request.form.get("teacher_comment"),
        )
        flash("复核申请已处理。", "success")
        if recheck.teacher_result == "need_modify":
            return redirect(url_for("teacher.modify_grade", grade_id=recheck.grade_id))
    except ReviewServiceError as exc:
        flash(str(exc), "error")
    return redirect(url_for("teacher.rechecks"))


@teacher_bp.route("/grades/<int:grade_id>/modify", methods=["GET", "POST"])
@teacher_required
def modify_grade(grade_id):
    teacher = get_teacher_for_user(current_user.user_id)
    try:
        context = modification_context(grade_id, teacher)
        if request.method == "POST":
            grade = submit_pending_modification(grade_id, teacher, request.form)
            flash("成绩修改已保存为待重发，重新发布前学生仍看到旧成绩。", "success")
            return redirect(url_for("teacher.assignment_students", assignment_id=grade.assignment_id))
    except (ReviewServiceError, GradeServiceError) as exc:
        flash(str(exc), "error")
        return redirect(url_for("teacher.rechecks"))
    return render_template("teacher/modify_grade.html", **context)


@teacher_bp.post("/grades/<int:grade_id>/modify-request")
@teacher_required
def request_modify_grade(grade_id):
    teacher = get_teacher_for_user(current_user.user_id)
    try:
        submit_modify_request(grade_id, teacher, request.form.get("reason"))
        flash("窗口期外修改申请已提交，等待管理员审批。", "success")
    except ReviewServiceError as exc:
        flash(str(exc), "error")
    return redirect(url_for("teacher.modify_grade", grade_id=grade_id))


@teacher_bp.route("/audit-logs")
@teacher_required
def audit_logs():
    teacher = get_teacher_for_user(current_user.user_id)
    rows = teacher_audit_rows(teacher) if teacher else []
    return render_template("teacher/audit_logs.html", rows=rows)
