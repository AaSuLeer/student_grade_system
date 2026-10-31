import sys
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app import create_app
from app.extensions import db
from app.models import (
    AIReport,
    AuditLog,
    Class,
    Course,
    CourseGradeTemplate,
    DashboardSnapshot,
    Enrollment,
    Grade,
    GradeModifyRequest,
    GradeYear,
    Major,
    RecheckRequest,
    Semester,
    Student,
    Teacher,
    TeachingAssignment,
    User,
)
from app.services.seed import seed_demo_data


def assert_true(condition, message):
    if not condition:
        raise AssertionError(message)


def login(client, username, password="000000"):
    return client.post(
        "/login",
        data={"username": username, "password": password},
        follow_redirects=False,
    )


def make_user(username, role):
    user = User(username=username, role=role, is_active_account=True)
    user.set_password("000000")
    db.session.add(user)
    db.session.flush()
    return user


def seed_phase5_data():
    major = Major(major_code="P5", major_name="Phase5 Major")
    year = GradeYear(year_code="27", year_name="Grade 2027")
    db.session.add_all([major, year])
    db.session.flush()

    class_ = Class(
        class_code="0927011",
        class_name="Phase5 Class",
        major_id=major.major_id,
        grade_year_id=year.grade_year_id,
    )
    course = Course(course_code="C950", course_name="Phase5 Course", credit=3, grade_mode="percentage")
    semester = Semester(semester_code="2026-P5", semester_name="Phase5 Semester", is_current=True)
    db.session.add_all([class_, course, semester])
    db.session.flush()

    teacher_user = make_user("T950", "teacher")
    other_teacher_user = make_user("T951", "teacher")
    student_user = make_user("092701101", "student")
    other_student_user = make_user("092701102", "student")
    db.session.flush()

    teacher = Teacher(user_id=teacher_user.user_id, teacher_no="T950", name="Phase5 Teacher")
    other_teacher = Teacher(user_id=other_teacher_user.user_id, teacher_no="T951", name="Other Phase5 Teacher")
    student = Student(
        user_id=student_user.user_id,
        student_no="092701101",
        name="Phase5 Student",
        major_id=major.major_id,
        grade_year_id=year.grade_year_id,
        class_id=class_.class_id,
    )
    other_student = Student(
        user_id=other_student_user.user_id,
        student_no="092701102",
        name="Other Phase5 Student",
        major_id=major.major_id,
        grade_year_id=year.grade_year_id,
        class_id=class_.class_id,
    )
    db.session.add_all([teacher, other_teacher, student, other_student])
    db.session.flush()

    template = CourseGradeTemplate(
        course_id=course.course_id,
        regular_weight=20,
        experiment_weight=0,
        midterm_weight=30,
        final_weight=50,
    )
    assignment = TeachingAssignment(
        teacher_id=teacher.teacher_id,
        course_id=course.course_id,
        class_id=class_.class_id,
        semester_id=semester.semester_id,
    )
    db.session.add_all([template, assignment])
    db.session.flush()
    db.session.add_all(
        [
            Enrollment(student_id=student.student_id, course_id=course.course_id, semester_id=semester.semester_id),
            Enrollment(student_id=other_student.student_id, course_id=course.course_id, semester_id=semester.semester_id),
        ]
    )
    db.session.commit()
    return assignment, student, other_student


def save_and_publish(client, assignment, student, other_student):
    client.post(
        f"/teacher/assignments/{assignment.assignment_id}/grades/save",
        data={
            f"regular_score_{student.student_id}": "80",
            f"midterm_score_{student.student_id}": "80",
            f"final_score_{student.student_id}": "80",
            f"regular_score_{other_student.student_id}": "90",
            f"midterm_score_{other_student.student_id}": "90",
            f"final_score_{other_student.student_id}": "90",
        },
    )
    client.post(f"/teacher/assignments/{assignment.assignment_id}/grades/publish")


def main():
    app = create_app("testing")
    with app.app_context():
        db.create_all()
        seed_demo_data()
        assignment, student, other_student = seed_phase5_data()
        client = app.test_client()

        login(client, "T950")
        save_and_publish(client, assignment, student, other_student)
        grade = Grade.query.filter_by(student_id=student.student_id, assignment_id=assignment.assignment_id).one()
        other_grade = Grade.query.filter_by(student_id=other_student.student_id, assignment_id=assignment.assignment_id).one()
        client.post(
            f"/teacher/assignments/{assignment.assignment_id}/grades/save",
            data={
                f"regular_score_{student.student_id}": "70",
                f"midterm_score_{student.student_id}": "70",
                f"final_score_{student.student_id}": "70",
            },
        )
        assert_true(grade.total_score == 80, "published grades cannot be changed through draft save")
        first_snapshot_count = DashboardSnapshot.query.count()
        first_report_count = AIReport.query.count()
        client.post("/logout")

        login(client, "092701101")
        recheck_baseline = RecheckRequest.query.count()
        short = client.post(
            f"/student/grades/{grade.grade_id}/recheck",
            data={"requested_items": ["regular_score"], "reason": "太短"},
        )
        assert_true(short.status_code == 302, "short recheck redirects")
        assert_true(RecheckRequest.query.count() == recheck_baseline, "short recheck rejected")
        client.post(
            f"/student/grades/{grade.grade_id}/recheck",
            data={"requested_items": ["regular_score", "total_score"], "reason": "我认为平时成绩和总评成绩需要复核。"},
        )
        assert_true(RecheckRequest.query.count() == recheck_baseline + 1, "recheck submitted")
        client.post(
            f"/student/grades/{grade.grade_id}/recheck",
            data={"requested_items": ["regular_score"], "reason": "重复提交同一门课程成绩复核申请。"},
        )
        assert_true(RecheckRequest.query.count() == recheck_baseline + 1, "duplicate recheck blocked")
        assert_true("Phase5 Course" in client.get("/student/rechecks").get_data(as_text=True), "student recheck records")
        client.post("/logout")

        login(client, "092701102")
        client.post(
            f"/student/grades/{other_grade.grade_id}/recheck",
            data={"requested_items": ["final_score"], "reason": "我认为期末成绩需要老师进一步复核。"},
        )
        client.post("/logout")

        login(client, "T950")
        page = client.get("/teacher/rechecks").get_data(as_text=True)
        assert_true("Phase5 Student" in page and "Other Phase5 Student" in page, "teacher sees own rechecks")
        first_recheck = RecheckRequest.query.filter_by(student_id=student.student_id).one()
        client.post(
            f"/teacher/rechecks/{first_recheck.recheck_id}/handle",
            data={"teacher_result": "no_change", "teacher_comment": "已复核，原成绩无误。"},
        )
        assert_true(first_recheck.status == "handled", "teacher handled no change")
        second_recheck = RecheckRequest.query.filter_by(student_id=other_student.student_id).one()
        need_modify = client.post(
            f"/teacher/rechecks/{second_recheck.recheck_id}/handle",
            data={"teacher_result": "need_modify", "teacher_comment": "需要进入修改流程。"},
        )
        assert_true(need_modify.headers["Location"].endswith(f"/teacher/grades/{other_grade.grade_id}/modify"), "need modify redirects")

        client.post(
            f"/teacher/grades/{grade.grade_id}/modify",
            data={
                "regular_score": "85",
                "midterm_score": "85",
                "final_score": "85",
                "reason": "窗口期内修正成绩录入误差。",
            },
        )
        assert_true(grade.pending_total_score == 85, "pending score stored")
        assert_true(grade.total_score == 80, "formal score unchanged before republish")
        client.post("/logout")

        login(client, "092701101")
        before_republish = client.get("/student/grades").get_data(as_text=True)
        assert_true("80" in before_republish and "85" not in before_republish, "student still sees old score")
        client.post("/logout")

        login(client, "T950")
        client.post(f"/teacher/assignments/{assignment.assignment_id}/republish")
        assert_true(grade.total_score == 85 and grade.pending_total_score is None, "republish applies pending score")
        assert_true(DashboardSnapshot.query.count() > first_snapshot_count, "republish updates snapshots")
        assert_true(AIReport.query.count() > first_report_count, "republish updates ai reports")

        grade.published_at = datetime.utcnow() - timedelta(days=8)
        db.session.commit()
        denied = client.post(
            f"/teacher/grades/{grade.grade_id}/modify",
            data={
                "regular_score": "88",
                "midterm_score": "88",
                "final_score": "88",
                "reason": "窗口期外直接修改应被拒绝。",
            },
        )
        assert_true(denied.status_code == 302 and grade.pending_total_score is None, "outside window direct modify denied")
        client.post(
            f"/teacher/grades/{grade.grade_id}/modify-request",
            data={"reason": "窗口期外发现成绩录入错误，申请临时修改权限。"},
        )
        modify_request = GradeModifyRequest.query.filter_by(grade_id=grade.grade_id).one()
        assert_true(modify_request.status == "pending", "modify request pending")
        client.post("/logout")

        login(client, "admin001")
        assert_true("Phase5 Course" in client.get("/admin/approvals").get_data(as_text=True), "admin sees approval")
        client.post(f"/admin/approvals/{modify_request.modify_request_id}/approve")
        assert_true(modify_request.status == "approved", "admin approved")
        assert_true(client.get("/admin/audit-logs?operation_type=teacher_modify_grade").status_code == 200, "admin audit filter")
        client.post("/logout")

        login(client, "T950")
        client.post(
            f"/teacher/grades/{grade.grade_id}/modify",
            data={
                "regular_score": "88",
                "midterm_score": "88",
                "final_score": "88",
                "reason": "使用管理员开放的临时权限修改成绩。",
            },
        )
        assert_true(modify_request.status == "used" and modify_request.used_at is not None, "temp permission used once")
        client.post(
            f"/teacher/grades/{grade.grade_id}/modify",
            data={
                "regular_score": "89",
                "midterm_score": "89",
                "final_score": "89",
                "reason": "临时权限使用后再次修改应被拒绝。",
            },
        )
        assert_true(grade.pending_total_score == 88, "used temp permission cannot modify again")
        assert_true("修改成绩" in client.get("/teacher/audit-logs").get_data(as_text=True), "teacher audit visible")
        client.post("/logout")

        login(client, "092701101")
        assert_true(client.get("/admin/audit-logs").status_code == 403, "student cannot access admin audit")
        assert_true(client.get("/teacher/audit-logs").status_code == 403, "student cannot access teacher audit")
        client.post("/logout")

        grade.modify_count = 3
        grade.pending_total_score = None
        db.session.commit()
        login(client, "T950")
        client.post(
            f"/teacher/grades/{grade.grade_id}/modify",
            data={
                "regular_score": "91",
                "midterm_score": "91",
                "final_score": "91",
                "reason": "超过修改次数上限应被拒绝。",
            },
        )
        assert_true(grade.pending_total_score is None, "modify count limit enforced")

        audit = AuditLog.query.filter_by(operation_type="teacher_modify_grade").first()
        assert_true(audit and audit.old_value and audit.new_value, "audit stores old and new values")

        db.session.remove()
        db.drop_all()
        db.engine.dispose()

    print("phase5 verification passed")


if __name__ == "__main__":
    main()
