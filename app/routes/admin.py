from flask import Blueprint, flash, redirect, render_template, request, send_file, url_for
from flask_login import current_user
from sqlalchemy import or_
from sqlalchemy.orm import joinedload

from app.extensions import db
from app.forms import (
    AdminForm,
    ClassForm,
    CollegeForm,
    CourseForm,
    CourseGradeTemplateForm,
    EnrollmentForm,
    GradePointRuleForm,
    GradeYearForm,
    MajorForm,
    SemesterForm,
    StudentForm,
    TeacherForm,
    TeachingAssignmentForm,
)
from app.models import (
    Admin,
    Class,
    College,
    Course,
    CourseGradeTemplate,
    Enrollment,
    GradePointRule,
    GradeYear,
    Major,
    Semester,
    Student,
    Teacher,
    TeachingAssignment,
    User,
)
from app.services.admin_data import (
    AdminDataError,
    admin_home_stats,
    create_admin,
    create_class,
    create_college,
    create_course,
    create_grade_point_rule,
    create_grade_year,
    create_major,
    create_semester,
    create_student,
    create_teacher,
    delete_simple_model,
    reset_user_password,
    set_user_enabled,
)
from app.services.admin_teaching import (
    AdminTeachingError,
    create_course_grade_template,
    create_enrollment,
    create_teaching_assignment,
    update_course_grade_template,
    update_enrollment,
    update_teaching_assignment,
)
from app.services.ai_service import ai_status_rows
from app.services.review_service import (
    ReviewServiceError,
    admin_audit_rows,
    approval_rows,
    approve_modify_request,
    reject_modify_request,
)
from app.services.phase6_service import (
    Phase6Error,
    admin_import_template,
    error_report_path,
    import_admin_data,
)
from app.utils.decorators import admin_required


admin_bp = Blueprint("admin", __name__, url_prefix="/admin")


def _flash_form_errors(form):
    for field_errors in form.errors.values():
        for error in field_errors:
            flash(error, "error")


def _users_redirect():
    return_to = request.form.get("return_to", "")
    if return_to.startswith("/admin/users"):
        return redirect(return_to)
    return redirect(url_for("admin.users"))


@admin_bp.route("/home")
@admin_required
def home():
    return render_template("admin/home.html", stats=admin_home_stats())


@admin_bp.route("/users")
@admin_required
def users():
    resource = request.args.get("resource", "teacher")
    if resource not in {"teacher", "student", "admin"}:
        resource = "teacher"

    keyword = request.args.get("q", "").strip()
    college_id = request.args.get("college_id", type=int)
    major_id = request.args.get("major_id", type=int)
    class_id = request.args.get("class_id", type=int)

    teachers = []
    students = []
    admins = []

    if resource == "teacher":
        query = Teacher.query.options(joinedload(Teacher.user), joinedload(Teacher.college))
        if college_id:
            query = query.filter(Teacher.college_id == college_id)
        if keyword:
            term = f"%{keyword}%"
            query = query.join(User).filter(
                or_(
                    Teacher.teacher_no.ilike(term),
                    Teacher.name.ilike(term),
                    Teacher.title.ilike(term),
                    User.username.ilike(term),
                )
            )
        teachers = query.order_by(Teacher.college_id, Teacher.teacher_no).all()
    elif resource == "student":
        query = Student.query.options(
            joinedload(Student.user),
            joinedload(Student.major).joinedload(Major.college),
            joinedload(Student.class_),
        )
        if college_id:
            query = query.join(Major).filter(Major.college_id == college_id)
        if major_id:
            query = query.filter(Student.major_id == major_id)
        if class_id:
            query = query.filter(Student.class_id == class_id)
        if keyword:
            term = f"%{keyword}%"
            query = query.join(User).filter(
                or_(
                    Student.student_no.ilike(term),
                    Student.name.ilike(term),
                    User.username.ilike(term),
                )
            )
        students = query.order_by(Student.major_id, Student.class_id, Student.student_no).all()
    else:
        query = Admin.query.options(joinedload(Admin.user))
        if keyword:
            term = f"%{keyword}%"
            query = query.join(User).filter(
                or_(
                    Admin.admin_no.ilike(term),
                    Admin.name.ilike(term),
                    User.username.ilike(term),
                )
            )
        admins = query.order_by(Admin.admin_no).all()

    return render_template(
        "admin/users.html",
        resource=resource,
        keyword=keyword,
        selected_college_id=college_id,
        selected_major_id=major_id,
        selected_class_id=class_id,
        colleges=College.query.order_by(College.college_name).all(),
        majors=Major.query.options(joinedload(Major.college)).order_by(Major.major_name).all(),
        classes=Class.query.options(joinedload(Class.major)).order_by(Class.class_name).all(),
        teachers=teachers,
        students=students,
        admins=admins,
        counts={
            "teacher": Teacher.query.count(),
            "student": Student.query.count(),
            "admin": Admin.query.count(),
        },
    )


@admin_bp.route("/ai-status")
@admin_required
def ai_status():
    return render_template("admin/ai_status.html", rows=ai_status_rows())


@admin_bp.route("/approvals")
@admin_required
def approvals():
    return render_template("admin/approvals.html", rows=approval_rows())


@admin_bp.post("/approvals/<int:modify_request_id>/approve")
@admin_required
def approve_grade_modify(modify_request_id):
    try:
        approve_modify_request(modify_request_id, current_user)
        flash("已开放 24 小时临时修改权限。", "success")
    except ReviewServiceError as exc:
        flash(str(exc), "error")
    return redirect(url_for("admin.approvals"))


@admin_bp.post("/approvals/<int:modify_request_id>/reject")
@admin_required
def reject_grade_modify(modify_request_id):
    try:
        reject_modify_request(modify_request_id, current_user)
        flash("已拒绝修改申请。", "success")
    except ReviewServiceError as exc:
        flash(str(exc), "error")
    return redirect(url_for("admin.approvals"))


@admin_bp.route("/audit-logs")
@admin_required
def audit_logs():
    return render_template("admin/audit_logs.html", rows=admin_audit_rows(request.args))


@admin_bp.route("/import/<entity>/template")
@admin_required
def import_template(entity):
    try:
        stream = admin_import_template(entity)
    except Phase6Error as exc:
        flash(str(exc), "error")
        return redirect(url_for("admin.data"))
    return send_file(stream, as_attachment=True, download_name=f"{entity}_导入模板.xlsx", mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")


@admin_bp.post("/import/<entity>")
@admin_required
def import_data(entity):
    try:
        result = import_admin_data(entity, request.files.get("data_file"))
        if result["ok"]:
            flash(f"已导入 {result['count']} 条基础数据。", "success")
        else:
            flash("导入失败，整表已拒绝，请下载错误报告。", "error")
            return redirect(url_for("admin.import_errors", token=result["token"]))
    except Phase6Error as exc:
        flash(str(exc), "error")
    return redirect(url_for("admin.data"))


@admin_bp.route("/import-errors/<token>")
@admin_required
def import_errors(token):
    path = error_report_path(token)
    return send_file(path, as_attachment=True, download_name="基础数据导入错误报告.xlsx", mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")


@admin_bp.post("/users/<int:user_id>/disable")
@admin_required
def disable_user(user_id):
    try:
        set_user_enabled(user_id, False)
        flash("账号已禁用。", "success")
    except AdminDataError as exc:
        flash(str(exc), "error")
    return _users_redirect()


@admin_bp.post("/users/<int:user_id>/enable")
@admin_required
def enable_user(user_id):
    try:
        set_user_enabled(user_id, True)
        flash("账号已启用。", "success")
    except AdminDataError as exc:
        flash(str(exc), "error")
    return _users_redirect()


@admin_bp.post("/users/<int:user_id>/reset-password")
@admin_required
def reset_password(user_id):
    try:
        reset_user_password(user_id)
        flash("密码已重置为 000000。", "success")
    except AdminDataError as exc:
        flash(str(exc), "error")
    return _users_redirect()


@admin_bp.route("/data")
@admin_required
def data():
    return render_template(
        "admin/data.html",
        colleges=College.query.order_by(College.college_id).all(),
        majors=Major.query.order_by(Major.major_id).all(),
        grade_years=GradeYear.query.order_by(GradeYear.grade_year_id).all(),
        classes=Class.query.order_by(Class.class_id).all(),
        students=Student.query.order_by(Student.student_id).all(),
        teachers=Teacher.query.order_by(Teacher.teacher_id).all(),
        admins=Admin.query.order_by(Admin.admin_id).all(),
        courses=Course.query.order_by(Course.course_id).all(),
        semesters=Semester.query.order_by(Semester.semester_id).all(),
        grade_point_rules=GradePointRule.query.order_by(GradePointRule.rule_id).all(),
    )


@admin_bp.post("/data/colleges")
@admin_required
def add_college():
    form = CollegeForm(request.form)
    if form.validate():
        try:
            create_college(form)
            flash("学院已创建。", "success")
        except AdminDataError as exc:
            flash(str(exc), "error")
    else:
        _flash_form_errors(form)
    return redirect(url_for("admin.data"))


@admin_bp.post("/data/majors")
@admin_required
def add_major():
    form = MajorForm(request.form)
    if form.validate():
        try:
            create_major(form)
            flash("专业已创建。", "success")
        except AdminDataError as exc:
            flash(str(exc), "error")
    else:
        _flash_form_errors(form)
    return redirect(url_for("admin.data"))


@admin_bp.post("/data/grade-years")
@admin_required
def add_grade_year():
    form = GradeYearForm(request.form)
    if form.validate():
        try:
            create_grade_year(form)
            flash("年级已创建。", "success")
        except AdminDataError as exc:
            flash(str(exc), "error")
    else:
        _flash_form_errors(form)
    return redirect(url_for("admin.data"))


@admin_bp.post("/data/classes")
@admin_required
def add_class():
    form = ClassForm(request.form)
    if form.validate():
        try:
            create_class(form)
            flash("班级已创建。", "success")
        except AdminDataError as exc:
            flash(str(exc), "error")
    else:
        _flash_form_errors(form)
    return redirect(url_for("admin.data"))


@admin_bp.post("/data/students")
@admin_required
def add_student():
    form = StudentForm(request.form)
    if form.validate():
        try:
            student_no = create_student(form)
            flash(f"学生已创建，账号为 {student_no}，初始密码 000000。", "success")
        except AdminDataError as exc:
            flash(str(exc), "error")
    else:
        _flash_form_errors(form)
    return redirect(url_for("admin.data"))


@admin_bp.post("/data/teachers")
@admin_required
def add_teacher():
    form = TeacherForm(request.form)
    if form.validate():
        try:
            create_teacher(form)
            flash("教师已创建，初始密码 000000。", "success")
        except AdminDataError as exc:
            flash(str(exc), "error")
    else:
        _flash_form_errors(form)
    return redirect(url_for("admin.data"))


@admin_bp.post("/data/admins")
@admin_required
def add_admin():
    form = AdminForm(request.form)
    if form.validate():
        try:
            create_admin(form)
            flash("管理员已创建，初始密码 000000。", "success")
        except AdminDataError as exc:
            flash(str(exc), "error")
    else:
        _flash_form_errors(form)
    return redirect(url_for("admin.data"))


@admin_bp.post("/data/courses")
@admin_required
def add_course():
    form = CourseForm(request.form)
    if form.validate():
        try:
            create_course(form)
            flash("课程已创建。", "success")
        except AdminDataError as exc:
            flash(str(exc), "error")
    else:
        _flash_form_errors(form)
    return redirect(url_for("admin.data"))


@admin_bp.post("/data/semesters")
@admin_required
def add_semester():
    form = SemesterForm(request.form)
    if form.validate():
        try:
            create_semester(form)
            flash("学期已创建。", "success")
        except AdminDataError as exc:
            flash(str(exc), "error")
    else:
        _flash_form_errors(form)
    return redirect(url_for("admin.data"))


@admin_bp.post("/data/grade-point-rules")
@admin_required
def add_grade_point_rule():
    form = GradePointRuleForm(request.form)
    if form.validate():
        try:
            create_grade_point_rule(form)
            flash("绩点规则已创建。", "success")
        except AdminDataError as exc:
            flash(str(exc), "error")
    else:
        _flash_form_errors(form)
    return redirect(url_for("admin.data"))


@admin_bp.post("/data/<entity>/<int:object_id>/delete")
@admin_required
def delete_data(entity, object_id):
    mapping = {
        "college": (College, "学院"),
        "major": (Major, "专业"),
        "grade-year": (GradeYear, "年级"),
        "class": (Class, "班级"),
        "course": (Course, "课程"),
        "semester": (Semester, "学期"),
        "grade-point-rule": (GradePointRule, "绩点规则"),
    }
    if entity not in mapping:
        flash("不支持删除该类型。", "error")
        return redirect(url_for("admin.data"))
    model, label = mapping[entity]
    try:
        delete_simple_model(model, object_id, label)
        flash(f"{label}已删除。", "success")
    except AdminDataError as exc:
        db.session.rollback()
        flash(str(exc), "error")
    return redirect(url_for("admin.data"))


@admin_bp.route("/teaching")
@admin_required
def teaching():
    return render_template(
        "admin/teaching.html",
        courses=Course.query.order_by(Course.course_id).all(),
        teachers=Teacher.query.order_by(Teacher.teacher_id).all(),
        classes=Class.query.order_by(Class.class_id).all(),
        semesters=Semester.query.order_by(Semester.semester_id).all(),
        students=Student.query.order_by(Student.student_id).all(),
        templates=CourseGradeTemplate.query.order_by(CourseGradeTemplate.template_id).all(),
        assignments=TeachingAssignment.query.order_by(TeachingAssignment.assignment_id).all(),
        enrollments=Enrollment.query.order_by(Enrollment.enrollment_id).all(),
    )


@admin_bp.post("/teaching/templates")
@admin_required
def add_template():
    form = CourseGradeTemplateForm(request.form)
    if form.validate():
        try:
            create_course_grade_template(form)
            flash("课程成绩构成模板已创建。", "success")
        except AdminTeachingError as exc:
            flash(str(exc), "error")
    else:
        _flash_form_errors(form)
    return redirect(url_for("admin.teaching"))


@admin_bp.post("/teaching/assignments")
@admin_required
def add_assignment():
    form = TeachingAssignmentForm(request.form)
    if form.validate():
        try:
            create_teaching_assignment(form)
            flash("授课关系已创建。", "success")
        except AdminTeachingError as exc:
            flash(str(exc), "error")
    else:
        _flash_form_errors(form)
    return redirect(url_for("admin.teaching"))


@admin_bp.post("/teaching/enrollments")
@admin_required
def add_enrollment():
    form = EnrollmentForm(request.form)
    if form.validate():
        try:
            create_enrollment(form)
            flash("修课关系已创建。", "success")
        except AdminTeachingError as exc:
            flash(str(exc), "error")
    else:
        _flash_form_errors(form)
    return redirect(url_for("admin.teaching"))


@admin_bp.post("/teaching/templates/<int:template_id>/edit")
@admin_required
def edit_template(template_id):
    form = CourseGradeTemplateForm(request.form)
    if form.validate():
        try:
            update_course_grade_template(template_id, form)
            flash("课程成绩构成模板已修改。", "success")
        except AdminTeachingError as exc:
            flash(str(exc), "error")
    else:
        _flash_form_errors(form)
    return redirect(url_for("admin.teaching"))


@admin_bp.post("/teaching/assignments/<int:assignment_id>/edit")
@admin_required
def edit_assignment(assignment_id):
    form = TeachingAssignmentForm(request.form)
    if form.validate():
        try:
            update_teaching_assignment(assignment_id, form)
            flash("授课关系已修改。", "success")
        except AdminTeachingError as exc:
            flash(str(exc), "error")
    else:
        _flash_form_errors(form)
    return redirect(url_for("admin.teaching"))


@admin_bp.post("/teaching/enrollments/<int:enrollment_id>/edit")
@admin_required
def edit_enrollment(enrollment_id):
    form = EnrollmentForm(request.form)
    if form.validate():
        try:
            update_enrollment(enrollment_id, form)
            flash("修课关系已修改。", "success")
        except AdminTeachingError as exc:
            flash(str(exc), "error")
    else:
        _flash_form_errors(form)
    return redirect(url_for("admin.teaching"))
