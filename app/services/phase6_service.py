import os
import uuid
from io import BytesIO
from pathlib import Path

from flask import current_app
from openpyxl import Workbook, load_workbook

from app.extensions import db
from app.models import (
    AuditLog,
    Class,
    College,
    Course,
    CourseGradeTemplate,
    Enrollment,
    Grade,
    GradePointRule,
    GradeYear,
    Major,
    Semester,
    Student,
    Teacher,
    TeachingAssignment,
    User,
)
from app.services.grade_service import (
    COMPONENTS,
    GRADE_STATUS_DRAFT,
    GRADE_STATUS_PUBLISHED_OPEN,
    active_components,
    calculate_total_and_point,
    get_active_template,
    parse_score,
)
from app.utils.audit import write_audit_log
from app.utils.display import GRADE_STATUS_LABELS


class Phase6Error(ValueError):
    pass


ERROR_REPORTS = {}


def _instance_dir(name):
    path = Path(current_app.instance_path) / name
    path.mkdir(parents=True, exist_ok=True)
    return path


def _xlsx_response(wb):
    stream = BytesIO()
    wb.save(stream)
    stream.seek(0)
    return stream


def _error_report(errors):
    wb = Workbook()
    ws = wb.active
    ws.title = "导入错误"
    ws.append(["行号", "学号/编号", "字段", "原因", "建议"])
    for row in errors:
        ws.append([row["row"], row["key"], row["field"], row["reason"], row["suggestion"]])
    token = uuid.uuid4().hex
    stream = BytesIO()
    wb.save(stream)
    ERROR_REPORTS[token] = stream.getvalue()
    return token


def error_report_path(token):
    data = ERROR_REPORTS.get(token)
    if data is None:
        raise Phase6Error("错误报告不存在或已清理。")
    return BytesIO(data)


def grade_import_template(assignment):
    template = get_active_template(assignment.course_id)
    wb = Workbook()
    ws = wb.active
    ws.title = "成绩导入模板"
    headers = ["学号", "姓名"]
    for score_field, _weight_field, label, weight in active_components(template):
        headers.append(f"{label}({weight}%)")
    ws.append(headers)
    students = (
        Student.query.join(Enrollment, Enrollment.student_id == Student.student_id)
        .filter(
            Student.class_id == assignment.class_id,
            Enrollment.course_id == assignment.course_id,
            Enrollment.semester_id == assignment.semester_id,
        )
        .order_by(Student.student_no)
        .all()
    )
    for student in students:
        ws.append([student.student_no, student.name])
    return _xlsx_response(wb)


def import_grades(assignment, file_storage, mode, teacher):
    if not file_storage or not file_storage.filename.endswith(".xlsx"):
        raise Phase6Error("请上传 xlsx 成绩文件。")
    template = get_active_template(assignment.course_id)
    components = active_components(template)
    wb = load_workbook(file_storage, data_only=True)
    ws = wb.active
    errors = []
    changes = []
    for idx, values in enumerate(ws.iter_rows(min_row=2, values_only=True), start=2):
        if not values or not values[0]:
            continue
        student_no = str(values[0]).strip()
        student = Student.query.filter_by(student_no=student_no, class_id=assignment.class_id).first()
        if not student:
            errors.append({"row": idx, "key": student_no, "field": "学号", "reason": "学生不属于该班级", "suggestion": "检查学号和班级"})
            continue
        enrollment = Enrollment.query.filter_by(
            student_id=student.student_id,
            course_id=assignment.course_id,
            semester_id=assignment.semester_id,
        ).first()
        if not enrollment:
            errors.append({"row": idx, "key": student_no, "field": "修课关系", "reason": "学生未修读该课程", "suggestion": "先创建修课关系"})
            continue
        scores = {}
        for col_offset, (score_field, _weight_field, label, _weight) in enumerate(components, start=2):
            try:
                score = parse_score("" if values[col_offset] is None else str(values[col_offset]))
            except Exception as exc:
                errors.append({"row": idx, "key": student_no, "field": label, "reason": str(exc), "suggestion": "填写 0-100 数字"})
                score = None
            if score is None:
                errors.append({"row": idx, "key": student_no, "field": label, "reason": "成绩为空", "suggestion": "补全启用分项成绩"})
            scores[score_field] = score
        for score_field, _weight_field, _label in COMPONENTS:
            scores.setdefault(score_field, None)
        if not any(error["row"] == idx for error in errors):
            changes.append((student, scores))
    if errors:
        return {"ok": False, "token": _error_report(errors), "count": 0}

    changed = 0
    for student, scores in changes:
        grade = Grade.query.filter_by(student_id=student.student_id, assignment_id=assignment.assignment_id).first()
        if grade and grade.grade_status == GRADE_STATUS_PUBLISHED_OPEN:
            raise Phase6Error("已发布成绩不能通过导入覆盖，请走成绩修改流程。")
        if not grade:
            grade = Grade(student_id=student.student_id, assignment_id=assignment.assignment_id, grade_status=GRADE_STATUS_DRAFT)
            db.session.add(grade)
        for field, value in scores.items():
            if mode == "empty" and getattr(grade, field) is not None:
                continue
            setattr(grade, field, value)
        score_map = {field: getattr(grade, field) for field, _weight, _label in COMPONENTS}
        grade.total_score, grade.grade_point = calculate_total_and_point(score_map, template)
        changed += 1
    write_audit_log(
        "teacher_import_grades",
        "success",
        "导入成绩草稿",
        object_type="TeachingAssignment",
        object_id=str(assignment.assignment_id),
        user=teacher.user,
        new_value={"rows": changed, "mode": mode},
    )
    db.session.commit()
    return {"ok": True, "token": None, "count": changed}


def export_grades(assignment, teacher):
    if assignment.teacher_id != teacher.teacher_id:
        raise Phase6Error("无权导出该班级成绩。")
    wb = Workbook()
    ws = wb.active
    ws.title = "正式成绩"
    ws.append(["课程名称", "课程代码", "班级", "学期", "学号", "姓名", "平时", "实验", "期中", "期末", "总评", "绩点", "成绩状态", "发布时间"])
    rows = Grade.query.filter_by(assignment_id=assignment.assignment_id, grade_status=GRADE_STATUS_PUBLISHED_OPEN).all()
    for grade in rows:
        ws.append([
            assignment.course.course_name,
            assignment.course.course_code,
            assignment.class_.class_name,
            assignment.semester.semester_name,
            grade.student.student_no,
            grade.student.name,
            grade.regular_score,
            grade.experiment_score,
            grade.midterm_score,
            grade.final_score,
            grade.total_score,
            float(grade.grade_point or 0),
            GRADE_STATUS_LABELS.get(grade.grade_status, grade.grade_status),
            grade.published_at,
        ])
    write_audit_log("teacher_export_grades", "success", "导出正式成绩", object_type="TeachingAssignment", object_id=str(assignment.assignment_id), user=teacher.user)
    db.session.commit()
    return _xlsx_response(wb)


ADMIN_IMPORT_HEADERS = {
    "colleges": ["college_code", "college_name"],
    "majors": ["major_code", "major_name", "college_code"],
    "grade-years": ["year_code", "year_name"],
    "classes": ["class_code", "class_name", "major_code", "year_code"],
    "students": ["student_no", "name", "class_code"],
    "teachers": ["teacher_no", "name", "title", "college_code"],
    "courses": ["course_code", "course_name", "credit", "grade_mode"],
    "semesters": ["semester_code", "semester_name", "is_current"],
    "templates": ["course_code", "regular_weight", "experiment_weight", "midterm_weight", "final_weight"],
    "assignments": ["teacher_no", "course_code", "class_code", "semester_code"],
    "enrollments": ["student_no", "course_code", "semester_code"],
    "grade-point-rules": ["rule_type", "label", "min_score", "max_score", "grade_point"],
}


def admin_import_template(entity):
    headers = ADMIN_IMPORT_HEADERS.get(entity)
    if not headers:
        raise Phase6Error("不支持该导入类型。")
    wb = Workbook()
    ws = wb.active
    ws.title = "导入模板"
    ws.append(headers)
    return _xlsx_response(wb)


def _cell(row, headers, name):
    value = row.get(name)
    return "" if value is None else str(value).strip()


def _ensure_user(username, role):
    if User.query.filter_by(username=username).first():
        raise Phase6Error(f"账号 {username} 已存在。")
    user = User(username=username, role=role, is_active_account=True)
    user.set_password("000000")
    db.session.add(user)
    db.session.flush()
    return user


def import_admin_data(entity, file_storage):
    headers = ADMIN_IMPORT_HEADERS.get(entity)
    if not headers:
        raise Phase6Error("不支持该导入类型。")
    wb = load_workbook(file_storage, data_only=True)
    ws = wb.active
    errors = []
    rows = []
    for idx, values in enumerate(ws.iter_rows(min_row=2, values_only=True), start=2):
        if not values or not any(values):
            continue
        row = dict(zip(headers, values))
        rows.append((idx, row))
    try:
        for idx, row in rows:
            if entity == "colleges":
                code = _cell(row, headers, "college_code")
                if College.query.filter_by(college_code=code).first():
                    raise Phase6Error("学院代码重复")
                db.session.add(
                    College(
                        college_code=code,
                        college_name=_cell(row, headers, "college_name"),
                    )
                )
            elif entity == "majors":
                code = _cell(row, headers, "major_code")
                if Major.query.filter_by(major_code=code).first():
                    raise Phase6Error("专业代码重复")
                college = College.query.filter_by(
                    college_code=_cell(row, headers, "college_code")
                ).one()
                db.session.add(
                    Major(
                        major_code=code,
                        major_name=_cell(row, headers, "major_name"),
                        college_id=college.college_id,
                    )
                )
            elif entity == "grade-years":
                code = _cell(row, headers, "year_code")
                if GradeYear.query.filter_by(year_code=code).first():
                    raise Phase6Error("年级代码重复")
                db.session.add(GradeYear(year_code=code, year_name=_cell(row, headers, "year_name")))
            elif entity == "classes":
                major = Major.query.filter_by(major_code=_cell(row, headers, "major_code")).one()
                year = GradeYear.query.filter_by(year_code=_cell(row, headers, "year_code")).one()
                code = _cell(row, headers, "class_code")
                if Class.query.filter_by(class_code=code).first():
                    raise Phase6Error("班级代码重复")
                db.session.add(Class(class_code=code, class_name=_cell(row, headers, "class_name"), major_id=major.major_id, grade_year_id=year.grade_year_id))
            elif entity == "students":
                class_ = Class.query.filter_by(class_code=_cell(row, headers, "class_code")).one()
                student_no = _cell(row, headers, "student_no")
                if Student.query.filter_by(student_no=student_no).first():
                    raise Phase6Error("学生学号重复")
                user = _ensure_user(student_no, "student")
                db.session.add(Student(user_id=user.user_id, student_no=student_no, name=_cell(row, headers, "name"), class_id=class_.class_id, major_id=class_.major_id, grade_year_id=class_.grade_year_id))
            elif entity == "teachers":
                teacher_no = _cell(row, headers, "teacher_no")
                if Teacher.query.filter_by(teacher_no=teacher_no).first():
                    raise Phase6Error("教师工号重复")
                college = College.query.filter_by(
                    college_code=_cell(row, headers, "college_code")
                ).one()
                user = _ensure_user(teacher_no, "teacher")
                db.session.add(
                    Teacher(
                        user_id=user.user_id,
                        teacher_no=teacher_no,
                        name=_cell(row, headers, "name"),
                        title=_cell(row, headers, "title") or None,
                        college_id=college.college_id,
                    )
                )
            elif entity == "courses":
                code = _cell(row, headers, "course_code")
                if Course.query.filter_by(course_code=code).first():
                    raise Phase6Error("课程代码重复")
                db.session.add(Course(course_code=code, course_name=_cell(row, headers, "course_name"), credit=float(_cell(row, headers, "credit") or 0), grade_mode=_cell(row, headers, "grade_mode") or "percentage"))
            elif entity == "semesters":
                code = _cell(row, headers, "semester_code")
                if Semester.query.filter_by(semester_code=code).first():
                    raise Phase6Error("学期代码重复")
                db.session.add(Semester(semester_code=code, semester_name=_cell(row, headers, "semester_name"), is_current=_cell(row, headers, "is_current") in ("1", "true", "是", "y", "Y")))
            elif entity == "templates":
                course = Course.query.filter_by(course_code=_cell(row, headers, "course_code")).one()
                db.session.add(CourseGradeTemplate(course_id=course.course_id, regular_weight=int(_cell(row, headers, "regular_weight") or 0), experiment_weight=int(_cell(row, headers, "experiment_weight") or 0), midterm_weight=int(_cell(row, headers, "midterm_weight") or 0), final_weight=int(_cell(row, headers, "final_weight") or 0)))
            elif entity == "assignments":
                teacher = Teacher.query.filter_by(teacher_no=_cell(row, headers, "teacher_no")).one()
                course = Course.query.filter_by(course_code=_cell(row, headers, "course_code")).one()
                class_ = Class.query.filter_by(class_code=_cell(row, headers, "class_code")).one()
                semester = Semester.query.filter_by(semester_code=_cell(row, headers, "semester_code")).one()
                db.session.add(TeachingAssignment(teacher_id=teacher.teacher_id, course_id=course.course_id, class_id=class_.class_id, semester_id=semester.semester_id))
            elif entity == "enrollments":
                student = Student.query.filter_by(student_no=_cell(row, headers, "student_no")).one()
                course = Course.query.filter_by(course_code=_cell(row, headers, "course_code")).one()
                semester = Semester.query.filter_by(semester_code=_cell(row, headers, "semester_code")).one()
                db.session.add(Enrollment(student_id=student.student_id, course_id=course.course_id, semester_id=semester.semester_id))
            elif entity == "grade-point-rules":
                db.session.add(GradePointRule(rule_type=_cell(row, headers, "rule_type"), label=_cell(row, headers, "label"), min_score=int(_cell(row, headers, "min_score") or 0), max_score=int(_cell(row, headers, "max_score") or 0), grade_point=float(_cell(row, headers, "grade_point") or 0)))
        write_audit_log("admin_import_data", "success", f"导入基础数据 {entity}", object_type=entity, new_value={"rows": len(rows)})
        db.session.commit()
        return {"ok": True, "count": len(rows), "token": None}
    except Exception as exc:
        db.session.rollback()
        errors.append({"row": idx if rows else 2, "key": entity, "field": "整表", "reason": str(exc), "suggestion": "检查编号唯一性和关联编号"})
        return {"ok": False, "count": 0, "token": _error_report(errors)}
