from sqlalchemy.exc import IntegrityError

from app.extensions import db
from app.models import (
    AICallLog,
    Admin,
    AuditLog,
    Class,
    College,
    Course,
    GradePointRule,
    GradeModifyRequest,
    GradeYear,
    Major,
    Semester,
    Student,
    Teacher,
    TeachingAssignment,
    User,
)
from app.utils.audit import write_audit_log


class AdminDataError(ValueError):
    pass


def _commit_or_raise(message):
    try:
        db.session.commit()
    except IntegrityError as exc:
        db.session.rollback()
        raise AdminDataError(message) from exc


def create_user(username, role):
    if User.query.filter_by(username=username).first():
        raise AdminDataError("账号已存在。")
    user = User(username=username, role=role, is_active_account=True)
    user.set_password("000000")
    db.session.add(user)
    db.session.flush()
    return user


def create_college(form):
    item = College(
        college_code=form.college_code.data.strip(),
        college_name=form.college_name.data.strip(),
    )
    db.session.add(item)
    write_audit_log("admin_create_college", "success", "创建学院", object_type="College")
    _commit_or_raise("学院代码已存在。")


def _resolve_college(college_id):
    if college_id:
        college = db.session.get(College, college_id)
        if not college:
            raise AdminDataError("所属学院不存在。")
        return college
    college = College.query.filter_by(college_code="UNASSIGNED").first()
    if not college:
        college = College(college_code="UNASSIGNED", college_name="未分配学院")
        db.session.add(college)
        db.session.flush()
    return college


def create_major(form):
    college = _resolve_college(form.college_id.data)
    item = Major(
        major_code=form.major_code.data.strip(),
        major_name=form.major_name.data.strip(),
        college_id=college.college_id,
    )
    db.session.add(item)
    write_audit_log("admin_create_major", "success", "创建专业", object_type="Major")
    _commit_or_raise("专业代码已存在。")


def create_grade_year(form):
    item = GradeYear(year_code=form.year_code.data.strip(), year_name=form.year_name.data.strip())
    db.session.add(item)
    write_audit_log("admin_create_grade_year", "success", "创建年级", object_type="GradeYear")
    _commit_or_raise("年级代码已存在。")


def create_class(form):
    major = db.session.get(Major, form.major_id.data)
    grade_year = db.session.get(GradeYear, form.grade_year_id.data)
    if not major or not grade_year:
        raise AdminDataError("专业或年级不存在。")
    item = Class(
        class_code=form.class_code.data.strip(),
        class_name=form.class_name.data.strip(),
        major_id=major.major_id,
        grade_year_id=grade_year.grade_year_id,
    )
    db.session.add(item)
    write_audit_log("admin_create_class", "success", "创建班级", object_type="Class")
    _commit_or_raise("班级代码已存在。")


def create_student(form):
    class_ = db.session.get(Class, form.class_id.data)
    major = db.session.get(Major, form.major_id.data)
    grade_year = db.session.get(GradeYear, form.grade_year_id.data)
    if not class_ or not major or not grade_year:
        raise AdminDataError("学生关联的班级、专业或年级不存在。")
    student_no = f"{class_.class_code}{form.sequence.data:02d}"
    user = create_user(student_no, "student")
    student = Student(
        user_id=user.user_id,
        student_no=student_no,
        name=form.name.data.strip(),
        class_id=class_.class_id,
        major_id=major.major_id,
        grade_year_id=grade_year.grade_year_id,
    )
    db.session.add(student)
    write_audit_log("admin_create_student", "success", "创建学生账号", object_type="Student")
    _commit_or_raise("学生学号已存在。")
    return student_no


def create_teacher(form):
    teacher_no = form.teacher_no.data.strip()
    college = _resolve_college(form.college_id.data)
    user = create_user(teacher_no, "teacher")
    teacher = Teacher(
        user_id=user.user_id,
        teacher_no=teacher_no,
        name=form.name.data.strip(),
        title=(form.title.data or "").strip() or None,
        college_id=college.college_id,
    )
    db.session.add(teacher)
    write_audit_log("admin_create_teacher", "success", "创建教师账号", object_type="Teacher")
    _commit_or_raise("教师工号已存在。")


def create_admin(form):
    admin_no = form.admin_no.data.strip()
    user = create_user(admin_no, "admin")
    admin = Admin(user_id=user.user_id, admin_no=admin_no, name=form.name.data.strip())
    db.session.add(admin)
    write_audit_log("admin_create_admin", "success", "创建管理员账号", object_type="Admin")
    _commit_or_raise("管理员编号已存在。")


def create_course(form):
    item = Course(
        course_code=form.course_code.data.strip(),
        course_name=form.course_name.data.strip(),
        credit=form.credit.data,
        grade_mode=form.grade_mode.data,
    )
    db.session.add(item)
    write_audit_log("admin_create_course", "success", "创建课程", object_type="Course")
    _commit_or_raise("课程代码已存在。")


def create_semester(form):
    if form.is_current.data:
        Semester.query.update({"is_current": False})
    item = Semester(
        semester_code=form.semester_code.data.strip(),
        semester_name=form.semester_name.data.strip(),
        is_current=bool(form.is_current.data),
    )
    db.session.add(item)
    write_audit_log("admin_create_semester", "success", "创建学期", object_type="Semester")
    _commit_or_raise("学期代码已存在。")


def create_grade_point_rule(form):
    if form.rule_type.data == "percentage":
        if form.min_score.data is None or form.max_score.data is None:
            raise AdminDataError("百分制规则必须填写最低分和最高分。")
        if form.min_score.data > form.max_score.data:
            raise AdminDataError("最低分不能高于最高分。")
    item = GradePointRule(
        rule_type=form.rule_type.data,
        label=form.label.data.strip(),
        min_score=form.min_score.data,
        max_score=form.max_score.data,
        grade_point=form.grade_point.data,
    )
    db.session.add(item)
    write_audit_log("admin_create_grade_point_rule", "success", "创建绩点规则", object_type="GradePointRule")
    _commit_or_raise("绩点规则已存在。")


def set_user_enabled(user_id, enabled):
    user = db.session.get(User, user_id)
    if not user:
        raise AdminDataError("账号不存在。")
    user.is_active_account = enabled
    write_audit_log(
        "admin_enable_user" if enabled else "admin_disable_user",
        "success",
        "启用账号" if enabled else "禁用账号",
        object_type="User",
        object_id=str(user.user_id),
    )
    db.session.commit()


def reset_user_password(user_id):
    user = db.session.get(User, user_id)
    if not user:
        raise AdminDataError("账号不存在。")
    user.set_password("000000")
    write_audit_log(
        "admin_reset_password",
        "success",
        "重置密码",
        object_type="User",
        object_id=str(user.user_id),
    )
    db.session.commit()


def delete_simple_model(model, object_id, label):
    item = db.session.get(model, object_id)
    if not item:
        raise AdminDataError("记录不存在。")
    db.session.delete(item)
    write_audit_log("admin_delete", "success", f"删除{label}", object_type=model.__name__)
    _commit_or_raise(f"{label}已有依赖关系，不能删除。")


def admin_home_stats():
    return {
        "user_count": User.query.count(),
        "student_count": Student.query.count(),
        "teacher_count": Teacher.query.count(),
        "course_count": Course.query.count(),
        "assignment_count": TeachingAssignment.query.count(),
        "pending_approval_count": GradeModifyRequest.query.filter_by(status="pending").count(),
        "ai_exception_count": AICallLog.query.filter_by(status="failed").count(),
    }
