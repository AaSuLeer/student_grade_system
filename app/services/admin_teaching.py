from sqlalchemy.exc import IntegrityError

from app.extensions import db
from app.models import Class, Course, CourseGradeTemplate, Enrollment, Semester, Student, Teacher, TeachingAssignment
from app.utils.audit import write_audit_log


class AdminTeachingError(ValueError):
    pass


def _commit_or_raise(message):
    try:
        db.session.commit()
    except IntegrityError as exc:
        db.session.rollback()
        raise AdminTeachingError(message) from exc


def create_course_grade_template(form):
    total = (
        form.regular_weight.data
        + form.experiment_weight.data
        + form.midterm_weight.data
        + form.final_weight.data
    )
    if total != 100:
        raise AdminTeachingError("成绩构成权重合计必须为 100%。")
    if not db.session.get(Course, form.course_id.data):
        raise AdminTeachingError("课程不存在。")
    item = CourseGradeTemplate(
        course_id=form.course_id.data,
        regular_weight=form.regular_weight.data,
        experiment_weight=form.experiment_weight.data,
        midterm_weight=form.midterm_weight.data,
        final_weight=form.final_weight.data,
    )
    db.session.add(item)
    write_audit_log("admin_create_grade_template", "success", "创建成绩构成模板", object_type="CourseGradeTemplate")
    _commit_or_raise("成绩构成模板创建失败。")


def create_teaching_assignment(form):
    if not db.session.get(Teacher, form.teacher_id.data):
        raise AdminTeachingError("教师不存在。")
    if not db.session.get(Course, form.course_id.data):
        raise AdminTeachingError("课程不存在。")
    if not db.session.get(Class, form.class_id.data):
        raise AdminTeachingError("班级不存在。")
    if not db.session.get(Semester, form.semester_id.data):
        raise AdminTeachingError("学期不存在。")
    item = TeachingAssignment(
        teacher_id=form.teacher_id.data,
        course_id=form.course_id.data,
        class_id=form.class_id.data,
        semester_id=form.semester_id.data,
    )
    db.session.add(item)
    write_audit_log("admin_create_teaching_assignment", "success", "创建授课关系", object_type="TeachingAssignment")
    _commit_or_raise("重复授课关系不能创建。")


def create_enrollment(form):
    if not db.session.get(Student, form.student_id.data):
        raise AdminTeachingError("学生不存在。")
    if not db.session.get(Course, form.course_id.data):
        raise AdminTeachingError("课程不存在。")
    if not db.session.get(Semester, form.semester_id.data):
        raise AdminTeachingError("学期不存在。")
    item = Enrollment(
        student_id=form.student_id.data,
        course_id=form.course_id.data,
        semester_id=form.semester_id.data,
    )
    db.session.add(item)
    write_audit_log("admin_create_enrollment", "success", "创建修课关系", object_type="Enrollment")
    _commit_or_raise("重复修课关系不能创建。")


def update_course_grade_template(template_id, form):
    item = db.session.get(CourseGradeTemplate, template_id)
    if not item:
        raise AdminTeachingError("课程成绩构成模板不存在。")
    total = sum(
        [
            form.regular_weight.data,
            form.experiment_weight.data,
            form.midterm_weight.data,
            form.final_weight.data,
        ]
    )
    if total != 100:
        raise AdminTeachingError("成绩构成权重合计必须为 100%。")
    if not db.session.get(Course, form.course_id.data):
        raise AdminTeachingError("课程不存在。")
    old_value = {
        "course_id": item.course_id,
        "regular_weight": item.regular_weight,
        "experiment_weight": item.experiment_weight,
        "midterm_weight": item.midterm_weight,
        "final_weight": item.final_weight,
    }
    item.course_id = form.course_id.data
    item.regular_weight = form.regular_weight.data
    item.experiment_weight = form.experiment_weight.data
    item.midterm_weight = form.midterm_weight.data
    item.final_weight = form.final_weight.data
    write_audit_log(
        "admin_update_grade_template",
        "success",
        "修改课程成绩构成模板",
        object_type="CourseGradeTemplate",
        object_id=item.template_id,
        old_value=old_value,
        new_value={
            "course_id": item.course_id,
            "regular_weight": item.regular_weight,
            "experiment_weight": item.experiment_weight,
            "midterm_weight": item.midterm_weight,
            "final_weight": item.final_weight,
        },
    )
    _commit_or_raise("课程成绩构成模板修改失败，可能存在重复课程模板。")


def update_teaching_assignment(assignment_id, form):
    item = db.session.get(TeachingAssignment, assignment_id)
    if not item:
        raise AdminTeachingError("授课关系不存在。")
    for model, object_id, message in [
        (Teacher, form.teacher_id.data, "教师不存在。"),
        (Course, form.course_id.data, "课程不存在。"),
        (Class, form.class_id.data, "班级不存在。"),
        (Semester, form.semester_id.data, "学期不存在。"),
    ]:
        if not db.session.get(model, object_id):
            raise AdminTeachingError(message)
    scope_changed = (
        item.course_id != form.course_id.data
        or item.class_id != form.class_id.data
        or item.semester_id != form.semester_id.data
    )
    if item.grades and scope_changed:
        raise AdminTeachingError("该授课任务已有成绩，只能更换教师，不能修改课程、班级或学期。")
    old_value = {
        "teacher_id": item.teacher_id,
        "course_id": item.course_id,
        "class_id": item.class_id,
        "semester_id": item.semester_id,
    }
    item.teacher_id = form.teacher_id.data
    item.course_id = form.course_id.data
    item.class_id = form.class_id.data
    item.semester_id = form.semester_id.data
    write_audit_log(
        "admin_update_teaching_assignment",
        "success",
        "修改授课关系",
        object_type="TeachingAssignment",
        object_id=item.assignment_id,
        old_value=old_value,
        new_value={
            "teacher_id": item.teacher_id,
            "course_id": item.course_id,
            "class_id": item.class_id,
            "semester_id": item.semester_id,
        },
    )
    _commit_or_raise("授课关系修改失败，修改后的关系可能已存在。")


def update_enrollment(enrollment_id, form):
    item = db.session.get(Enrollment, enrollment_id)
    if not item:
        raise AdminTeachingError("修课关系不存在。")
    for model, object_id, message in [
        (Student, form.student_id.data, "学生不存在。"),
        (Course, form.course_id.data, "课程不存在。"),
        (Semester, form.semester_id.data, "学期不存在。"),
    ]:
        if not db.session.get(model, object_id):
            raise AdminTeachingError(message)
    changed = (
        item.student_id != form.student_id.data
        or item.course_id != form.course_id.data
        or item.semester_id != form.semester_id.data
    )
    if changed:
        assignment = TeachingAssignment.query.filter_by(
            course_id=item.course_id,
            semester_id=item.semester_id,
            class_id=item.student.class_id,
        ).first()
        if assignment and any(grade.student_id == item.student_id for grade in assignment.grades):
            raise AdminTeachingError("该修课关系已有成绩记录，不能修改学生、课程或学期。")
    old_value = {
        "student_id": item.student_id,
        "course_id": item.course_id,
        "semester_id": item.semester_id,
    }
    item.student_id = form.student_id.data
    item.course_id = form.course_id.data
    item.semester_id = form.semester_id.data
    write_audit_log(
        "admin_update_enrollment",
        "success",
        "修改修课关系",
        object_type="Enrollment",
        object_id=item.enrollment_id,
        old_value=old_value,
        new_value={
            "student_id": item.student_id,
            "course_id": item.course_id,
            "semester_id": item.semester_id,
        },
    )
    _commit_or_raise("修课关系修改失败，修改后的关系可能已存在。")
