ROLE_LABELS = {
    "admin": "管理员",
    "teacher": "教师",
    "student": "学生",
}

GRADE_STATUS_LABELS = {
    "draft": "草稿",
    "published_open": "已发布",
}

RECHECK_STATUS_LABELS = {
    "pending": "待处理",
    "handled": "已处理",
}

RECHECK_RESULT_LABELS = {
    "no_change": "无需修改",
    "need_modify": "需要修改",
    "invalid": "申请无效 / 理由不足",
}

AI_STATUS_LABELS = {
    "success": "生成成功",
    "failed": "生成失败",
    "not_generated": "暂未生成",
}

AI_REPORT_TYPE_LABELS = {
    "student_overall": "学生综合报告",
    "student_course": "学生单科报告",
    "student_exam": "学生试卷分析",
    "teacher_class": "教师班级报告",
    "eva_chat": "Eva 对话",
    "exam_analysis": "学生试卷分析",
}

AI_CALL_TYPE_LABELS = {
    "mock_ai": "Mock AI",
    "llm_api": "真实模型接口",
    "eva_chat": "Eva 助手",
    "exam_analysis": "千问试卷识别",
    "exam_analysis_mock": "试卷识别测试",
}

FIELD_LABELS = {
    "regular_score": "平时成绩",
    "experiment_score": "实验成绩",
    "midterm_score": "期中成绩",
    "final_score": "期末成绩",
    "total_score": "总评成绩",
}

OPERATION_LABELS = {
    "teacher_save_grade_draft": "保存成绩草稿",
    "teacher_publish_grades": "发布成绩",
    "teacher_republish_grades": "重新发布成绩",
    "teacher_modify_grade": "修改成绩",
    "teacher_import_grades": "导入成绩",
    "teacher_export_grades": "导出成绩",
    "teacher_handle_recheck": "处理复核",
    "teacher_upload_exam_file": "上传试卷",
    "student_submit_recheck": "提交复核",
    "teacher_request_grade_modify": "提交修改申请",
    "admin_approve_grade_modify": "审批通过修改",
    "admin_reject_grade_modify": "审批拒绝修改",
    "admin_import_data": "导入基础数据",
    "generate_ai_report": "生成 AI 报告",
    "generate_dashboard_snapshot": "生成看板快照",
    "login_success": "登录成功",
    "login_failed": "登录失败",
    "logout": "退出登录",
    "change_password": "修改密码",
}

IMPORTANT_TEACHER_OPERATIONS = {
    "teacher_save_grade_draft",
    "teacher_publish_grades",
    "teacher_republish_grades",
    "teacher_modify_grade",
    "teacher_import_grades",
    "teacher_export_grades",
    "teacher_handle_recheck",
    "teacher_upload_exam_file",
    "teacher_request_grade_modify",
}


def label(mapping, value):
    return mapping.get(value, value or "-")


def register_display_filters(app):
    app.jinja_env.filters["role_label"] = lambda value: label(ROLE_LABELS, value)
    app.jinja_env.filters["grade_status_label"] = lambda value: label(GRADE_STATUS_LABELS, value)
    app.jinja_env.filters["recheck_status_label"] = lambda value: label(RECHECK_STATUS_LABELS, value)
    app.jinja_env.filters["recheck_result_label"] = lambda value: label(RECHECK_RESULT_LABELS, value)
    app.jinja_env.filters["ai_status_label"] = lambda value: label(AI_STATUS_LABELS, value)
    app.jinja_env.filters["ai_report_type_label"] = lambda value: label(AI_REPORT_TYPE_LABELS, value)
    app.jinja_env.filters["ai_call_type_label"] = lambda value: label(AI_CALL_TYPE_LABELS, value)
    app.jinja_env.filters["field_label"] = lambda value: label(FIELD_LABELS, value)
    app.jinja_env.filters["operation_label"] = lambda value: label(OPERATION_LABELS, value)
