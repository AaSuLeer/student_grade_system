from wtforms import BooleanField, DecimalField, Form, IntegerField, SelectField, StringField
from wtforms.validators import DataRequired, Length, NumberRange, Optional


class CollegeForm(Form):
    college_code = StringField("学院代码", validators=[DataRequired(), Length(max=20)])
    college_name = StringField("学院名称", validators=[DataRequired(), Length(max=100)])


class MajorForm(Form):
    major_code = StringField("专业代码", validators=[DataRequired(), Length(max=20)])
    major_name = StringField("专业名称", validators=[DataRequired(), Length(max=100)])
    college_id = IntegerField("所属学院", validators=[Optional()])


class GradeYearForm(Form):
    year_code = StringField("年级代码", validators=[DataRequired(), Length(max=10)])
    year_name = StringField("年级名称", validators=[DataRequired(), Length(max=30)])


class ClassForm(Form):
    class_code = StringField("班级代码", validators=[DataRequired(), Length(max=30)])
    class_name = StringField("班级名称", validators=[DataRequired(), Length(max=100)])
    major_id = IntegerField("专业", validators=[DataRequired()])
    grade_year_id = IntegerField("年级", validators=[DataRequired()])


class StudentForm(Form):
    name = StringField("学生姓名", validators=[DataRequired(), Length(max=80)])
    class_id = IntegerField("班级", validators=[DataRequired()])
    major_id = IntegerField("专业", validators=[DataRequired()])
    grade_year_id = IntegerField("年级", validators=[DataRequired()])
    sequence = IntegerField("班内序号", validators=[DataRequired(), NumberRange(min=1, max=99)])


class TeacherForm(Form):
    teacher_no = StringField("教师工号", validators=[DataRequired(), Length(max=30)])
    name = StringField("教师姓名", validators=[DataRequired(), Length(max=80)])
    title = StringField("职称", validators=[Optional(), Length(max=80)])
    college_id = IntegerField("所属学院", validators=[Optional()])


class AdminForm(Form):
    admin_no = StringField("管理员编号", validators=[DataRequired(), Length(max=30)])
    name = StringField("管理员姓名", validators=[DataRequired(), Length(max=80)])


class CourseForm(Form):
    course_code = StringField("课程代码", validators=[DataRequired(), Length(max=30)])
    course_name = StringField("课程名称", validators=[DataRequired(), Length(max=120)])
    credit = DecimalField("学分", places=1, validators=[DataRequired(), NumberRange(min=0, max=20)])
    grade_mode = SelectField(
        "成绩模式",
        choices=[("percentage", "百分制"), ("level", "等级制")],
        validators=[DataRequired()],
    )


class SemesterForm(Form):
    semester_code = StringField("学期代码", validators=[DataRequired(), Length(max=30)])
    semester_name = StringField("学期名称", validators=[DataRequired(), Length(max=80)])
    is_current = BooleanField("当前学期")


class GradePointRuleForm(Form):
    rule_type = SelectField(
        "规则类型",
        choices=[("percentage", "百分制"), ("level", "等级制")],
        validators=[DataRequired()],
    )
    label = StringField("规则名称", validators=[DataRequired(), Length(max=50)])
    min_score = IntegerField("最低分", validators=[Optional(), NumberRange(min=0, max=100)])
    max_score = IntegerField("最高分", validators=[Optional(), NumberRange(min=0, max=100)])
    grade_point = DecimalField("绩点", places=1, validators=[DataRequired(), NumberRange(min=0, max=5)])


class CourseGradeTemplateForm(Form):
    course_id = IntegerField("课程", validators=[DataRequired()])
    regular_weight = IntegerField("平时权重", validators=[NumberRange(min=0, max=100)])
    experiment_weight = IntegerField("实验权重", validators=[NumberRange(min=0, max=100)])
    midterm_weight = IntegerField("期中权重", validators=[NumberRange(min=0, max=100)])
    final_weight = IntegerField("期末权重", validators=[NumberRange(min=0, max=100)])


class TeachingAssignmentForm(Form):
    teacher_id = IntegerField("教师", validators=[DataRequired()])
    course_id = IntegerField("课程", validators=[DataRequired()])
    class_id = IntegerField("班级", validators=[DataRequired()])
    semester_id = IntegerField("学期", validators=[DataRequired()])


class EnrollmentForm(Form):
    student_id = IntegerField("学生", validators=[DataRequired()])
    course_id = IntegerField("课程", validators=[DataRequired()])
    semester_id = IntegerField("学期", validators=[DataRequired()])
