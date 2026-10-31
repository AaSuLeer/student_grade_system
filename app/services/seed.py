from datetime import datetime, timedelta

from app.extensions import db
from app.models import (
    AICallLog,
    AIReport,
    Admin,
    Class,
    College,
    Course,
    CourseGradeTemplate,
    Enrollment,
    Grade,
    GradeModifyRequest,
    GradePointRule,
    GradeYear,
    KnowledgeErrorRecord,
    Major,
    PublishEvent,
    RecheckRequest,
    Semester,
    Student,
    Teacher,
    TeachingAssignment,
    User,
)
from app.services.grade_service import calculate_grade_point
from app.services.snapshot_service import generate_snapshots_for_publish_event
from app.services.ai_service import generate_ai_reports_for_publish_event


STUDENT_NAMES = [
    "林嘉禾", "周予安", "陈思远", "顾清扬", "沈若宁", "陆明澈", "许知夏", "宋亦辰", "何云舒", "唐景行",
    "梁雨桐", "蒋星河", "韩沐阳", "曹语微", "魏书瑶", "叶子衿", "程望舒", "傅青岚", "邱念北", "钟怀瑾",
    "孟知行", "范若溪", "贺闻舟", "夏清越", "乔以宁", "石景明", "罗嘉树", "任听澜", "白予川", "苏晚晴",
]


def _get_or_create_user(username, role):
    user = User.query.filter_by(username=username).first()
    if not user:
        user = User(username=username, role=role, is_active_account=True)
        user.set_password("000000")
        db.session.add(user)
        db.session.flush()
    return user


def _course(code, name, credit, mode):
    item = Course.query.filter_by(course_code=code).first()
    if not item:
        item = Course(course_code=code, course_name=name, credit=credit, grade_mode=mode)
        db.session.add(item)
    else:
        item.course_name = name
        item.credit = credit
        item.grade_mode = mode
    db.session.flush()
    return item


def _template(course, weights):
    item = CourseGradeTemplate.query.filter_by(course_id=course.course_id).first()
    if not item:
        item = CourseGradeTemplate(course_id=course.course_id)
        db.session.add(item)
    item.regular_weight, item.experiment_weight, item.midterm_weight, item.final_weight = weights
    item.is_active = True
    db.session.flush()
    return item


def _assignment(teacher, course, class_, semester):
    item = TeachingAssignment.query.filter_by(
        teacher_id=teacher.teacher_id,
        course_id=course.course_id,
        class_id=class_.class_id,
        semester_id=semester.semester_id,
    ).first()
    if not item:
        item = TeachingAssignment(teacher_id=teacher.teacher_id, course_id=course.course_id, class_id=class_.class_id, semester_id=semester.semester_id)
        db.session.add(item)
        db.session.flush()
    return item


def _enroll(student, course, semester):
    item = Enrollment.query.filter_by(student_id=student.student_id, course_id=course.course_id, semester_id=semester.semester_id).first()
    if not item:
        db.session.add(Enrollment(student_id=student.student_id, course_id=course.course_id, semester_id=semester.semester_id))


def _published_grade(student, assignment, base):
    grade = Grade.query.filter_by(student_id=student.student_id, assignment_id=assignment.assignment_id).first()
    if not grade:
        grade = Grade(student_id=student.student_id, assignment_id=assignment.assignment_id)
        db.session.add(grade)
    grade.regular_score = min(100, base)
    grade.experiment_score = min(100, base + 2) if assignment.course.templates[0].experiment_weight else None
    grade.midterm_score = min(100, base + 1)
    grade.final_score = min(100, base + 3)
    scores = {
        "regular_score": grade.regular_score,
        "experiment_score": grade.experiment_score,
        "midterm_score": grade.midterm_score,
        "final_score": grade.final_score,
    }
    template = CourseGradeTemplate.query.filter_by(course_id=assignment.course_id, is_active=True).first()
    total = 0
    for field, weight_field, _label in [
        ("regular_score", "regular_weight", "平时"),
        ("experiment_score", "experiment_weight", "实验"),
        ("midterm_score", "midterm_weight", "期中"),
        ("final_score", "final_weight", "期末"),
    ]:
        weight = getattr(template, weight_field)
        if weight:
            total += (scores[field] or 0) * weight / 100
    grade.total_score = round(total)
    grade.grade_point = calculate_grade_point(grade.total_score)
    grade.grade_status = "published_open"
    grade.published_at = datetime.utcnow()
    return grade


def seed_demo_data():
    college = College.query.filter_by(college_code="CEM").first() or College(
        college_code="CEM"
    )
    college.college_name = "经济与管理学院"
    db.session.add(college)
    db.session.flush()

    major = Major.query.filter_by(major_code="01").first() or Major(major_code="01")
    major.major_name = "信息管理与信息系统"
    major.college_id = college.college_id
    db.session.add(major)
    grade_year = GradeYear.query.filter_by(year_code="23").first() or GradeYear(year_code="23")
    grade_year.year_name = "2023级"
    db.session.add(grade_year)
    semester = Semester.query.filter_by(semester_code="2026-SP").first() or Semester(semester_code="2026-SP")
    semester.semester_name = "2026 春季学期"
    semester.is_current = True
    db.session.add(semester)
    db.session.flush()

    classes = []
    for code, name in [("0923011", "信管2301"), ("0923012", "信管2302")]:
        item = Class.query.filter_by(class_code=code).first() or Class(class_code=code)
        item.class_name = name
        item.major_id = major.major_id
        item.grade_year_id = grade_year.grade_year_id
        db.session.add(item)
        classes.append(item)
    db.session.flush()

    admin_user = _get_or_create_user("admin001", "admin")
    admin = Admin.query.filter_by(user_id=admin_user.user_id).first()
    if not admin:
        db.session.add(Admin(user_id=admin_user.user_id, admin_no="admin001", name="系统管理员"))

    teacher_specs = [
        ("T001", "穆庭深", "教授"), ("T002", "秦远航", "副教授"), ("T003", "谢知衡", "讲师"),
        ("T004", "方若谷", "副教授"), ("T005", "林静澜", "讲师"),
    ]
    teachers = []
    for no, name, title in teacher_specs:
        user = _get_or_create_user(no, "teacher")
        teacher = Teacher.query.filter_by(user_id=user.user_id).first()
        if not teacher:
            teacher = Teacher(user_id=user.user_id, teacher_no=no)
            db.session.add(teacher)
        teacher.name = name
        teacher.title = title
        teacher.college_id = college.college_id
        teachers.append(teacher)
    db.session.flush()

    students = []
    for index, name in enumerate(STUDENT_NAMES, start=1):
        class_ = classes[0] if index <= 15 else classes[1]
        seq = index if index <= 15 else index - 15
        student_no = f"{class_.class_code}{seq:02d}"
        user = _get_or_create_user(student_no, "student")
        student = Student.query.filter_by(user_id=user.user_id).first()
        if not student:
            student = Student(user_id=user.user_id, student_no=student_no, name=name, major_id=major.major_id, grade_year_id=grade_year.grade_year_id, class_id=class_.class_id)
            db.session.add(student)
        student.name = name
        student.student_no = student_no
        student.major_id = major.major_id
        student.grade_year_id = grade_year.grade_year_id
        student.class_id = class_.class_id
        students.append(student)
    db.session.flush()

    courses = [
        (_course("C101", "管理信息系统", 3, "percentage"), (20, 0, 30, 50)),
        (_course("C102", "数据库原理", 3, "percentage"), (20, 0, 30, 50)),
        (_course("C103", "运筹学", 3, "percentage"), (20, 0, 30, 50)),
        (_course("C104", "商务数据分析", 2.5, "percentage"), (30, 0, 20, 50)),
        (_course("C105", "信息系统建模", 2.5, "percentage"), (10, 0, 40, 50)),
        (_course("C106", "Python 数据实践", 2, "percentage"), (20, 20, 20, 40)),
        (_course("C107", "学术写作与表达", 1.5, "level"), (0, 0, 0, 100)),
        (_course("C108", "创新创业实践", 1.5, "level"), (0, 0, 0, 100)),
    ]
    for course, weights in courses:
        _template(course, weights)

    for rule in [
        ("percentage", "标准90-100", 90, 100, 5.0),
        ("percentage", "标准80-89", 80, 89, 4.0),
        ("percentage", "强化70-79", 70, 79, 3.2),
        ("level", "优秀", None, None, 5.0),
        ("level", "良好", None, None, 4.0),
    ]:
        if not GradePointRule.query.filter_by(rule_type=rule[0], label=rule[1]).first():
            db.session.add(GradePointRule(rule_type=rule[0], label=rule[1], min_score=rule[2], max_score=rule[3], grade_point=rule[4]))

    assignments = []
    for class_index, class_ in enumerate(classes):
        for course_index, (course, _weights) in enumerate(courses):
            assignments.append(_assignment(teachers[(course_index + class_index) % len(teachers)], course, class_, semester))
            for student in [item for item in students if item.class_id == class_.class_id]:
                _enroll(student, course, semester)
    db.session.flush()

    for assignment in assignments[:4]:
        class_students = [item for item in students if item.class_id == assignment.class_id]
        for offset, student in enumerate(class_students):
            _published_grade(student, assignment, 72 + (offset % 20))
        event = PublishEvent.query.filter_by(assignment_id=assignment.assignment_id).first()
        if not event:
            event = PublishEvent(assignment_id=assignment.assignment_id, teacher_id=assignment.teacher_id, event_type="demo_publish")
            db.session.add(event)
            db.session.flush()
            generate_snapshots_for_publish_event(assignment, event)
            generate_ai_reports_for_publish_event(assignment, event)

    first_grade = Grade.query.first()
    if first_grade and not first_grade.knowledge_errors:
        db.session.add(KnowledgeErrorRecord(grade_id=first_grade.grade_id, student_id=first_grade.student_id, course_id=first_grade.assignment.course_id, exam_name="期末", knowledge_point="系统边界识别", error_count=3))
        db.session.add(KnowledgeErrorRecord(grade_id=first_grade.grade_id, student_id=first_grade.student_id, course_id=first_grade.assignment.course_id, exam_name="期末", knowledge_point="数据流建模", error_count=2))
    if first_grade and not RecheckRequest.query.filter_by(grade_id=first_grade.grade_id).first():
        db.session.add(RecheckRequest(grade_id=first_grade.grade_id, student_id=first_grade.student_id, requested_items=["final_score", "total_score"], reason="我认为期末成绩和总评成绩需要复核。", status="pending"))
    if first_grade and not GradeModifyRequest.query.filter_by(grade_id=first_grade.grade_id).first():
        db.session.add(GradeModifyRequest(grade_id=first_grade.grade_id, teacher_id=first_grade.assignment.teacher_id, reason="窗口期外发现录入误差，申请临时修改权限。", status="pending", requested_at=datetime.utcnow() - timedelta(days=1)))
    if not AICallLog.query.filter_by(status="failed", report_type="teacher_class").first():
        db.session.add(AICallLog(call_type="mock_ai", report_type="teacher_class", status="failed", failure_reason="演示数据：Mock AI 失败", course_id=courses[0][0].course_id, class_size=15, field_count=6, retry_count=0, task_id="demo-ai-failure"))
    if not AIReport.query.filter_by(generate_status="failed", report_type="teacher_class").first():
        db.session.add(AIReport(owner_role="teacher", report_type="teacher_class", teacher_id=teachers[0].teacher_id, class_id=classes[0].class_id, course_id=courses[0][0].course_id, semester_id=semester.semester_id, generate_status="failed", report_content=None, generated_at=datetime.utcnow()))

    db.session.commit()
