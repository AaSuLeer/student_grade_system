from datetime import datetime
from decimal import Decimal, ROUND_HALF_UP

from sqlalchemy import select

from app.extensions import db
from app.models import (
    AuditLog,
    CourseGradeTemplate,
    Enrollment,
    Grade,
    PublishEvent,
    Student,
    Teacher,
    TeachingAssignment,
)
from app.utils.audit import write_audit_log


GRADE_STATUS_DRAFT = "draft"
GRADE_STATUS_PUBLISHED_OPEN = "published_open"


class GradeServiceError(ValueError):
    pass


COMPONENTS = [
    ("regular_score", "regular_weight", "平时成绩"),
    ("experiment_score", "experiment_weight", "实验成绩"),
    ("midterm_score", "midterm_weight", "期中成绩"),
    ("final_score", "final_weight", "期末成绩"),
]


LEVEL_GRADE_POINTS = {
    "不及格": Decimal("0.0"),
    "及格": Decimal("2.0"),
    "中等": Decimal("3.0"),
    "良好": Decimal("4.0"),
    "优秀": Decimal("5.0"),
}


def get_teacher_for_user(user_id):
    return Teacher.query.filter_by(user_id=user_id).first()


def get_assignment_for_teacher(assignment_id, teacher):
    if not teacher:
        raise GradeServiceError("教师资料不存在。")
    assignment = TeachingAssignment.query.filter_by(
        assignment_id=assignment_id, teacher_id=teacher.teacher_id
    ).first()
    if not assignment:
        raise GradeServiceError("无权访问该授课任务。")
    return assignment


def get_active_template(course_id):
    template = CourseGradeTemplate.query.filter_by(course_id=course_id, is_active=True).first()
    if not template:
        raise GradeServiceError("该课程尚未配置成绩构成模板。")
    return template


def active_components(template):
    return [
        (score_field, weight_field, label, getattr(template, weight_field))
        for score_field, weight_field, label in COMPONENTS
        if getattr(template, weight_field) > 0
    ]


def assignment_students(assignment):
    enrolled_student_ids = select(Enrollment.student_id).where(
        Enrollment.course_id == assignment.course_id,
        Enrollment.semester_id == assignment.semester_id,
    )
    return (
        Student.query.filter(
            Student.class_id == assignment.class_id,
            Student.student_id.in_(enrolled_student_ids),
        )
        .order_by(Student.student_no)
        .all()
    )


def existing_grades_by_student(assignment):
    grades = Grade.query.filter_by(assignment_id=assignment.assignment_id).all()
    return {grade.student_id: grade for grade in grades}


def parse_score(value):
    text = (value or "").strip()
    if not text:
        return None
    try:
        decimal_value = Decimal(text)
    except Exception as exc:
        raise GradeServiceError("成绩必须为数字。") from exc
    rounded = int(decimal_value.quantize(Decimal("1"), rounding=ROUND_HALF_UP))
    if rounded < 0 or rounded > 100:
        raise GradeServiceError("成绩必须在 0-100 范围内。")
    return rounded


def calculate_total_and_point(scores, template):
    total = Decimal("0")
    for score_field, weight_field, _label in COMPONENTS:
        weight = getattr(template, weight_field)
        if weight <= 0:
            continue
        score = scores.get(score_field)
        if score is None:
            return None, None
        total += Decimal(score) * Decimal(weight) / Decimal(100)
    total_int = int(total.quantize(Decimal("1"), rounding=ROUND_HALF_UP))
    return total_int, calculate_grade_point(total_int)


def calculate_grade_point(total_score):
    if total_score is None or total_score < 60:
        return Decimal("0.0")
    point = (Decimal(total_score) - Decimal(50)) / Decimal(10)
    if point > Decimal("5.0"):
        point = Decimal("5.0")
    return point.quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)


def build_rows(assignment):
    template = get_active_template(assignment.course_id)
    students = assignment_students(assignment)
    grades = existing_grades_by_student(assignment)
    rows = []
    for student in students:
        rows.append({"student": student, "grade": grades.get(student.student_id)})
    return template, rows


def assignment_publish_status(assignment):
    students = assignment_students(assignment)
    grades = existing_grades_by_student(assignment)
    template = CourseGradeTemplate.query.filter_by(
        course_id=assignment.course_id, is_active=True
    ).first()
    if template:
        active_score_fields = [
            score_field
            for score_field, weight_field, _label in COMPONENTS
            if getattr(template, weight_field) > 0
        ]
        complete_count = sum(
            1
            for student in students
            if grades.get(student.student_id)
            and all(
                getattr(grades[student.student_id], score_field) is not None
                for score_field in active_score_fields
            )
        )
    else:
        complete_count = 0
    latest_publish = (
        PublishEvent.query.filter_by(assignment_id=assignment.assignment_id)
        .order_by(PublishEvent.published_at.desc(), PublishEvent.publish_event_id.desc())
        .first()
    )
    published_count = sum(
        1
        for student in students
        if grades.get(student.student_id)
        and grades[student.student_id].grade_status == GRADE_STATUS_PUBLISHED_OPEN
    )
    total_count = len(students)
    is_published = latest_publish is not None or (
        total_count > 0 and published_count == total_count
    )
    if is_published:
        state = "published"
    elif total_count > 0 and complete_count == total_count:
        state = "draft_ready"
    else:
        state = "draft_incomplete"
    return {
        "state": state,
        "total_count": total_count,
        "complete_count": complete_count,
        "missing_count": total_count - complete_count,
        "published_count": published_count,
        "published_at": latest_publish.published_at if latest_publish else None,
    }


def _ensure_student_in_assignment(student_id, assignment):
    student = db.session.get(Student, student_id)
    if not student or student.class_id != assignment.class_id:
        raise GradeServiceError("学生不属于该授课班级。")
    enrollment = Enrollment.query.filter_by(
        student_id=student_id,
        course_id=assignment.course_id,
        semester_id=assignment.semester_id,
    ).first()
    if not enrollment:
        raise GradeServiceError("学生未修读该课程。")
    return student


def save_grade_drafts(assignment, form_data, teacher):
    template = get_active_template(assignment.course_id)
    students = assignment_students(assignment)
    if not students:
        raise GradeServiceError("该授课任务没有可录入成绩的修课学生。")

    changed = 0
    for student in students:
        scores = {}
        row_has_value = False
        for score_field, weight_field, _label in COMPONENTS:
            if getattr(template, weight_field) <= 0:
                scores[score_field] = None
                continue
            value = form_data.get(f"{score_field}_{student.student_id}")
            score = parse_score(value)
            scores[score_field] = score
            row_has_value = row_has_value or score is not None

        if not row_has_value:
            continue

        _ensure_student_in_assignment(student.student_id, assignment)
        grade = Grade.query.filter_by(
            student_id=student.student_id, assignment_id=assignment.assignment_id
        ).first()
        if grade and grade.grade_status == GRADE_STATUS_PUBLISHED_OPEN:
            raise GradeServiceError("已发布成绩请通过成绩修改流程处理。")
        if not grade:
            grade = Grade(
                student_id=student.student_id,
                assignment_id=assignment.assignment_id,
                grade_status=GRADE_STATUS_DRAFT,
            )
            db.session.add(grade)

        total_score, grade_point = calculate_total_and_point(scores, template)
        for field, value in scores.items():
            setattr(grade, field, value)
        grade.total_score = total_score
        grade.grade_point = grade_point
        if grade.grade_status != GRADE_STATUS_PUBLISHED_OPEN:
            grade.grade_status = GRADE_STATUS_DRAFT
        changed += 1

    if changed == 0:
        raise GradeServiceError("没有可保存的成绩。")

    write_audit_log(
        "teacher_save_grade_draft",
        "success",
        "保存成绩草稿",
        object_type="TeachingAssignment",
        object_id=str(assignment.assignment_id),
        user=teacher.user,
    )
    db.session.commit()
    return changed


def publish_grades(assignment, teacher, allow_republish=False):
    previous_publishes = PublishEvent.query.filter_by(
        assignment_id=assignment.assignment_id
    ).count()
    has_published_grades = (
        Grade.query.filter_by(
            assignment_id=assignment.assignment_id,
            grade_status=GRADE_STATUS_PUBLISHED_OPEN,
        ).first()
        is not None
    )
    if (previous_publishes or has_published_grades) and not allow_republish:
        raise GradeServiceError(
            "该授课任务的成绩已经发布。后续变更请通过成绩修改和重新发布流程处理。"
        )

    template = get_active_template(assignment.course_id)
    students = assignment_students(assignment)
    if not students:
        raise GradeServiceError("该授课任务没有修课学生，不能发布。")

    grades = existing_grades_by_student(assignment)
    missing = []
    invalid = []

    for student in students:
        grade = grades.get(student.student_id)
        if not grade:
            missing.append(student.student_no)
            continue
        scores = {score_field: getattr(grade, score_field) for score_field, _weight, _label in COMPONENTS}
        for score_field, weight_field, label in COMPONENTS:
            if getattr(template, weight_field) <= 0:
                continue
            score = scores.get(score_field)
            if score is None:
                missing.append(f"{student.student_no}:{label}")
            elif score < 0 or score > 100:
                invalid.append(f"{student.student_no}:{label}")
        total_score, grade_point = calculate_total_and_point(scores, template)
        if total_score is None:
            continue
        grade.total_score = total_score
        grade.grade_point = grade_point

    if missing:
        raise GradeServiceError("存在缺失成绩，不能发布：" + "、".join(missing[:6]))
    if invalid:
        raise GradeServiceError("存在非法成绩，不能发布：" + "、".join(invalid[:6]))

    published_at = datetime.utcnow()
    publish_event = PublishEvent(
        assignment_id=assignment.assignment_id,
        teacher_id=teacher.teacher_id,
        event_type="republish" if previous_publishes else "first_publish",
        published_at=published_at,
    )
    db.session.add(publish_event)
    db.session.flush()
    for student in students:
        grades[student.student_id].grade_status = GRADE_STATUS_PUBLISHED_OPEN
        grades[student.student_id].published_at = published_at

    write_audit_log(
        "teacher_publish_grades",
        "success",
        "发布成绩",
        object_type="TeachingAssignment",
        object_id=str(assignment.assignment_id),
        user=teacher.user,
    )
    db.session.commit()
    try:
        from app.services.snapshot_service import generate_snapshots_for_publish_event

        generate_snapshots_for_publish_event(assignment, publish_event)
    except Exception as exc:
        db.session.rollback()
        write_audit_log(
            "generate_dashboard_snapshot",
            "failed",
            f"生成看板快照失败：{exc}",
            object_type="TeachingAssignment",
            object_id=str(assignment.assignment_id),
            user=teacher.user,
        )
        db.session.commit()
    try:
        from app.services.ai_service import generate_ai_reports_for_publish_event

        generate_ai_reports_for_publish_event(assignment, publish_event)
    except Exception as exc:
        db.session.rollback()
        write_audit_log(
            "generate_ai_report",
            "failed",
            f"生成 AI 报告失败：{exc}",
            object_type="TeachingAssignment",
            object_id=str(assignment.assignment_id),
            user=teacher.user,
        )
        db.session.commit()
    return publish_event


def student_course_rows(student):
    enrollments = (
        Enrollment.query.filter_by(student_id=student.student_id)
        .order_by(Enrollment.enrollment_id)
        .all()
    )
    rows = []
    for enrollment in enrollments:
        assignment = TeachingAssignment.query.filter_by(
            course_id=enrollment.course_id,
            semester_id=enrollment.semester_id,
            class_id=student.class_id,
        ).first()
        grade = None
        if assignment:
            grade = Grade.query.filter_by(
                assignment_id=assignment.assignment_id,
                student_id=student.student_id,
                grade_status=GRADE_STATUS_PUBLISHED_OPEN,
            ).first()
        rows.append({"enrollment": enrollment, "assignment": assignment, "grade": grade})
    return rows


def get_student_published_grade(grade_id, student):
    grade = Grade.query.filter_by(
        grade_id=grade_id,
        student_id=student.student_id,
        grade_status=GRADE_STATUS_PUBLISHED_OPEN,
    ).first()
    if not grade:
        raise GradeServiceError("无权查看该成绩。")
    template = get_active_template(grade.assignment.course_id)
    return grade, template
