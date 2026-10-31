from collections import Counter
from decimal import Decimal, ROUND_HALF_UP

from app.extensions import db
from app.models import (
    AIReport,
    CourseGradeTemplate,
    DashboardSnapshot,
    Enrollment,
    Grade,
    KnowledgeErrorRecord,
    Semester,
    Student,
    TeachingAssignment,
)
from app.services.grade_service import GRADE_STATUS_PUBLISHED_OPEN


SNAPSHOT_STUDENT_COURSE = "student_course"
SNAPSHOT_STUDENT_OVERALL = "student_overall"
SNAPSHOT_TEACHER_CLASS = "teacher_class"

AI_STUDENT_COURSE = "student_course"
AI_STUDENT_EXAM = "student_exam"
AI_STUDENT_OVERALL = "student_overall"
AI_TEACHER_CLASS = "teacher_class"


def _float(value, default=0.0):
    if value is None:
        return default
    return float(value)


def _one_decimal(value):
    return float(Decimal(str(value)).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP))


def _two_decimal(value):
    return float(Decimal(str(value)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def _latest_snapshot(snapshot_type, **filters):
    query = DashboardSnapshot.query.filter_by(snapshot_type=snapshot_type, **filters)
    return query.order_by(DashboardSnapshot.created_at.desc(), DashboardSnapshot.snapshot_id.desc()).first()


def _latest_report(report_type, **filters):
    query = AIReport.query.filter_by(report_type=report_type, **filters)
    return query.order_by(AIReport.generated_at.desc(), AIReport.report_id.desc()).first()


def _published_grades_for_assignment(assignment):
    return (
        Grade.query.filter_by(
            assignment_id=assignment.assignment_id,
            grade_status=GRADE_STATUS_PUBLISHED_OPEN,
        )
        .order_by(Grade.student_id)
        .all()
    )


def _published_grades_for_student(student):
    return (
        Grade.query.filter_by(
            student_id=student.student_id,
            grade_status=GRADE_STATUS_PUBLISHED_OPEN,
        )
        .join(TeachingAssignment, Grade.assignment_id == TeachingAssignment.assignment_id)
        .order_by(TeachingAssignment.semester_id, TeachingAssignment.course_id)
        .all()
    )


def _weighted_gpa(grades):
    total_credit = Decimal("0")
    total_point = Decimal("0")
    for grade in grades:
        credit = Decimal(str(grade.assignment.course.credit or 0))
        point = Decimal(str(grade.grade_point or 0))
        total_credit += credit
        total_point += credit * point
    if total_credit == 0:
        return Decimal("0.0")
    return (total_point / total_credit).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)


def _total_credits(grades):
    total = sum(Decimal(str(grade.assignment.course.credit or 0)) for grade in grades)
    return _one_decimal(total)


def _score_distribution(grades):
    bins = [
        ("0-59", 0, 59),
        ("60-69", 60, 69),
        ("70-79", 70, 79),
        ("80-89", 80, 89),
        ("90-100", 90, 100),
    ]
    values = []
    for label, low, high in bins:
        count = sum(1 for grade in grades if grade.total_score is not None and low <= grade.total_score <= high)
        values.append({"name": label, "value": count})
    return values


def _knowledge_summary(grades, limit=30):
    grade_ids = [grade.grade_id for grade in grades]
    if not grade_ids:
        return [], []
    records = KnowledgeErrorRecord.query.filter(KnowledgeErrorRecord.grade_id.in_(grade_ids)).all()
    counter = Counter()
    detail = []
    for record in records:
        counter[record.knowledge_point] += record.error_count or 0
        detail.append(
            {
                "knowledge_point": record.knowledge_point,
                "error_count": record.error_count or 0,
                "exam_name": record.exam_name or "-",
            }
        )
    top = [
        {"name": name, "value": count}
        for name, count in counter.most_common(limit)
    ]
    return top, detail


def _peer_band(student, gpa):
    peers = Student.query.filter_by(
        major_id=student.major_id,
        grade_year_id=student.grade_year_id,
    ).all()
    peer_gpas = []
    for peer in peers:
        grades = _published_grades_for_student(peer)
        if grades:
            peer_gpas.append(float(_weighted_gpa(grades)))
    if not peer_gpas:
        return "暂无同级对比"
    below_or_equal = sum(1 for value in peer_gpas if value <= float(gpa))
    percentile = below_or_equal / len(peer_gpas) * 100
    if percentile >= 80:
        return "前 20%"
    if percentile >= 60:
        return "前 40%"
    if percentile >= 40:
        return "中位段"
    if percentile >= 20:
        return "后 40%"
    return "后 20%"


def _unpublished_count(student):
    count = 0
    enrollments = Enrollment.query.filter_by(student_id=student.student_id).all()
    for enrollment in enrollments:
        assignment = TeachingAssignment.query.filter_by(
            course_id=enrollment.course_id,
            semester_id=enrollment.semester_id,
            class_id=student.class_id,
        ).first()
        if not assignment:
            count += 1
            continue
        grade = Grade.query.filter_by(
            assignment_id=assignment.assignment_id,
            student_id=student.student_id,
            grade_status=GRADE_STATUS_PUBLISHED_OPEN,
        ).first()
        if not grade:
            count += 1
    return count


def _student_overall_chart_data(student):
    grades = _published_grades_for_student(student)
    gpa = _weighted_gpa(grades)
    course_rows = []
    for grade in grades:
        course_rows.append(
            {
                "grade_id": grade.grade_id,
                "course_code": grade.assignment.course.course_code,
                "course_name": grade.assignment.course.course_name,
                "semester_name": grade.assignment.semester.semester_name,
                "credit": _float(grade.assignment.course.credit),
                "total_score": grade.total_score,
                "grade_point": _float(grade.grade_point),
            }
        )
    radar = [
        {"name": row["course_name"], "value": row["grade_point"]}
        for row in course_rows[:8]
    ]
    top5 = sorted(course_rows, key=lambda row: row["grade_point"], reverse=True)[:5]
    low_hints = [
        row
        for row in course_rows
        if row["grade_point"] < 2.0 or row["grade_point"] <= _float(gpa) - 1.0
    ]
    current_semester = Semester.query.filter_by(is_current=True).first()
    current_grades = [
        grade for grade in grades
        if current_semester and grade.assignment.semester_id == current_semester.semester_id
    ]
    current_gpa = _weighted_gpa(current_grades) if current_grades else gpa
    return {
        "student_name": student.name,
        "student_no": student.student_no,
        "major_name": student.major.major_name,
        "grade_year_name": student.grade_year.year_name,
        "class_name": student.class_.class_name,
        "current_semester": current_semester.semester_name if current_semester else "未设置",
        "overall_gpa": _float(gpa),
        "current_semester_gpa": _float(current_gpa),
        "peer_band": _peer_band(student, gpa),
        "published_count": len(grades),
        "unpublished_count": _unpublished_count(student),
        "total_credits": _total_credits(grades),
        "course_rows": course_rows,
        "radar": radar,
        "top5": top5,
        "low_hints": low_hints,
    }


def _student_course_chart_data(grade, template):
    components = []
    for score_field, weight_field, label in [
        ("regular_score", "regular_weight", "平时成绩"),
        ("experiment_score", "experiment_weight", "实验成绩"),
        ("midterm_score", "midterm_weight", "期中成绩"),
        ("final_score", "final_weight", "期末成绩"),
    ]:
        weight = getattr(template, weight_field)
        if weight <= 0:
            continue
        score = getattr(grade, score_field)
        components.append(
            {
                "name": label,
                "score": score,
                "weight": weight,
                "contribution": _two_decimal((score or 0) * weight / 100),
            }
        )
    top, detail = _knowledge_summary([grade], limit=20)
    return {
        "course_name": grade.assignment.course.course_name,
        "total_score": grade.total_score,
        "grade_point": _float(grade.grade_point),
        "components": components,
        "knowledge_top20": top,
        "knowledge_details": detail,
    }


def _teacher_class_chart_data(assignment, grades):
    top30, detail = _knowledge_summary(grades, limit=30)
    return {
        "course_name": assignment.course.course_name,
        "class_name": assignment.class_.class_name,
        "semester_name": assignment.semester.semester_name,
        "student_count": len(grades),
        "distribution": _score_distribution(grades),
        "knowledge_top10": top30[:10],
        "knowledge_top30": top30,
        "knowledge_details": detail,
    }


def _summary_stats(grades):
    scores = [grade.total_score for grade in grades if grade.total_score is not None]
    if not scores:
        return None, None, None, None, None
    count = len(scores)
    average = Decimal(str(sum(scores) / count)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    highest = max(scores)
    lowest = min(scores)
    pass_rate = Decimal(str(sum(1 for score in scores if score >= 60) * 100 / count)).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP
    )
    excellent_rate = Decimal(str(sum(1 for score in scores if score >= 90) * 100 / count)).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP
    )
    return average, highest, lowest, pass_rate, excellent_rate


def generate_snapshots_for_publish_event(assignment, publish_event):
    grades = _published_grades_for_assignment(assignment)
    template = CourseGradeTemplate.query.filter_by(course_id=assignment.course_id, is_active=True).first()
    average, highest, lowest, pass_rate, excellent_rate = _summary_stats(grades)
    teacher_snapshot = DashboardSnapshot(
        snapshot_type=SNAPSHOT_TEACHER_CLASS,
        publish_event_id=publish_event.publish_event_id,
        teacher_id=assignment.teacher_id,
        class_id=assignment.class_id,
        course_id=assignment.course_id,
        semester_id=assignment.semester_id,
        average_score=average,
        highest_score=highest,
        lowest_score=lowest,
        pass_rate=pass_rate,
        excellent_rate=excellent_rate,
        chart_data=_teacher_class_chart_data(assignment, grades),
    )
    db.session.add(teacher_snapshot)

    for grade in grades:
        course_snapshot = DashboardSnapshot(
            snapshot_type=SNAPSHOT_STUDENT_COURSE,
            publish_event_id=publish_event.publish_event_id,
            student_id=grade.student_id,
            teacher_id=assignment.teacher_id,
            class_id=assignment.class_id,
            course_id=assignment.course_id,
            semester_id=assignment.semester_id,
            average_score=average,
            highest_score=highest,
            lowest_score=lowest,
            pass_rate=pass_rate,
            excellent_rate=excellent_rate,
            chart_data=_student_course_chart_data(grade, template),
        )
        overall_snapshot = DashboardSnapshot(
            snapshot_type=SNAPSHOT_STUDENT_OVERALL,
            publish_event_id=publish_event.publish_event_id,
            student_id=grade.student_id,
            semester_id=assignment.semester_id,
            chart_data=_student_overall_chart_data(grade.student),
        )
        db.session.add_all([course_snapshot, overall_snapshot])
    db.session.commit()


def student_home_context(student):
    snapshot = _latest_snapshot(SNAPSHOT_STUDENT_OVERALL, student_id=student.student_id)
    chart_data = snapshot.chart_data if snapshot and snapshot.chart_data else _student_overall_chart_data(student)
    return {"student": student, "snapshot": snapshot, "data": chart_data}


def student_dashboard_context(student):
    snapshot = _latest_snapshot(SNAPSHOT_STUDENT_OVERALL, student_id=student.student_id)
    data = snapshot.chart_data if snapshot and snapshot.chart_data else _student_overall_chart_data(student)
    report = _latest_report(AI_STUDENT_OVERALL, student_id=student.student_id)
    return {"student": student, "snapshot": snapshot, "data": data, "report": report}


def student_grade_detail_context(grade, template):
    snapshot = _latest_snapshot(
        SNAPSHOT_STUDENT_COURSE,
        student_id=grade.student_id,
        course_id=grade.assignment.course_id,
        semester_id=grade.assignment.semester_id,
    )
    live_data = _student_course_chart_data(grade, template)
    data = dict(snapshot.chart_data) if snapshot and snapshot.chart_data else {}
    data.update(live_data)
    report = _latest_report(
        AI_STUDENT_EXAM,
        student_id=grade.student_id,
        course_id=grade.assignment.course_id,
        semester_id=grade.assignment.semester_id,
    )
    return {"snapshot": snapshot, "data": data, "report": report}


def teacher_dashboard_context(assignment):
    snapshot = _latest_snapshot(
        SNAPSHOT_TEACHER_CLASS,
        teacher_id=assignment.teacher_id,
        class_id=assignment.class_id,
        course_id=assignment.course_id,
        semester_id=assignment.semester_id,
    )
    grades = _published_grades_for_assignment(assignment)
    live_data = _teacher_class_chart_data(assignment, grades)
    data = dict(snapshot.chart_data) if snapshot and snapshot.chart_data else {}
    data.update(live_data)
    report = _latest_report(
        AI_TEACHER_CLASS,
        teacher_id=assignment.teacher_id,
        class_id=assignment.class_id,
        course_id=assignment.course_id,
        semester_id=assignment.semester_id,
    )
    return {"assignment": assignment, "snapshot": snapshot, "data": data, "report": report}


def teacher_score_rows(assignment):
    return _published_grades_for_assignment(assignment)
