"""Seed the Information Systems Analysis and Design workflow data.

This script is intentionally idempotent. It creates one course, assigns T001
to every existing class in the current semester, enrolls every student, and
creates one complete unpublished grade draft per student.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app import create_app
from app.extensions import db
from app.models import (
    Class,
    Course,
    CourseGradeTemplate,
    Enrollment,
    Grade,
    Semester,
    Student,
    Teacher,
    TeachingAssignment,
)
from app.services.grade_service import calculate_total_and_point


COURSE_CODE = "ISAD001"
COURSE_NAME = "信息系统分析与设计"
TEACHER_NO = "T001"
WEIGHTS = {
    "regular_weight": 20,
    "experiment_weight": 0,
    "midterm_weight": 20,
    "final_weight": 60,
}


def score_set(student):
    seed = sum(ord(char) for char in student.student_no)
    return {
        "regular_score": 78 + seed % 18,
        "experiment_score": None,
        "midterm_score": 72 + (seed * 3) % 23,
        "final_score": 68 + (seed * 7) % 28,
    }


def seed():
    teacher = Teacher.query.filter_by(teacher_no=TEACHER_NO).first()
    if not teacher:
        raise RuntimeError(f"Teacher {TEACHER_NO} does not exist.")

    semester = Semester.query.filter_by(is_current=True).order_by(Semester.semester_id).first()
    if not semester:
        raise RuntimeError("No current semester exists.")

    course = Course.query.filter_by(course_code=COURSE_CODE).first()
    if not course:
        course = Course(
            course_code=COURSE_CODE,
            course_name=COURSE_NAME,
            credit=3,
            grade_mode="percentage",
        )
        db.session.add(course)
    else:
        course.course_name = COURSE_NAME
        course.credit = 3
        course.grade_mode = "percentage"
    db.session.flush()

    template = CourseGradeTemplate.query.filter_by(
        course_id=course.course_id,
        is_active=True,
    ).first()
    if not template:
        template = CourseGradeTemplate(course_id=course.course_id, is_active=True)
        db.session.add(template)
    for field, value in WEIGHTS.items():
        setattr(template, field, value)
    db.session.flush()

    assignments = {}
    for class_ in Class.query.order_by(Class.class_code).all():
        assignment = TeachingAssignment.query.filter_by(
            teacher_id=teacher.teacher_id,
            course_id=course.course_id,
            class_id=class_.class_id,
            semester_id=semester.semester_id,
        ).first()
        if not assignment:
            assignment = TeachingAssignment(
                teacher_id=teacher.teacher_id,
                course_id=course.course_id,
                class_id=class_.class_id,
                semester_id=semester.semester_id,
            )
            db.session.add(assignment)
            db.session.flush()
        assignments[class_.class_id] = assignment

    created_enrollments = 0
    created_grades = 0
    updated_grades = 0
    students = Student.query.order_by(Student.student_no).all()
    for student in students:
        assignment = assignments.get(student.class_id)
        if not assignment:
            raise RuntimeError(f"No assignment exists for student {student.student_no}.")

        enrollment = Enrollment.query.filter_by(
            student_id=student.student_id,
            course_id=course.course_id,
            semester_id=semester.semester_id,
        ).first()
        if not enrollment:
            db.session.add(
                Enrollment(
                    student_id=student.student_id,
                    course_id=course.course_id,
                    semester_id=semester.semester_id,
                )
            )
            created_enrollments += 1

        grade = Grade.query.filter_by(
            student_id=student.student_id,
            assignment_id=assignment.assignment_id,
        ).first()
        if not grade:
            grade = Grade(
                student_id=student.student_id,
                assignment_id=assignment.assignment_id,
            )
            db.session.add(grade)
            created_grades += 1
        else:
            updated_grades += 1

        scores = score_set(student)
        for field, value in scores.items():
            setattr(grade, field, value)
        grade.total_score, grade.grade_point = calculate_total_and_point(scores, template)
        grade.grade_status = "draft"
        grade.published_at = None
        grade.pending_regular_score = None
        grade.pending_experiment_score = None
        grade.pending_midterm_score = None
        grade.pending_final_score = None
        grade.pending_total_score = None
        grade.pending_grade_point = None
        grade.pending_modify_reason = None

    db.session.commit()
    return {
        "course": f"{course.course_code} {course.course_name}",
        "teacher": teacher.teacher_no,
        "semester": semester.semester_code,
        "assignments": len(assignments),
        "students": len(students),
        "created_enrollments": created_enrollments,
        "created_grades": created_grades,
        "updated_grades": updated_grades,
    }


if __name__ == "__main__":
    app = create_app()
    with app.app_context():
        print(seed())
