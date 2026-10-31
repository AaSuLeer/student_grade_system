import base64
import json
import mimetypes
import os
import re
import tempfile
import uuid
import zipfile
from dataclasses import dataclass
from datetime import datetime
from io import BytesIO
from pathlib import Path
from urllib import error, request
from xml.etree import ElementTree

from flask import current_app

from app.extensions import db
from app.models import AICallLog, AIReport, Grade, KnowledgeErrorRecord
from app.services.ai_service import AiSettings, MockAiService, RealAiService, _read_prompt_pack
from app.services.grade_service import (
    GRADE_STATUS_DRAFT,
    assignment_students,
)
from app.services.snapshot_service import (
    AI_STUDENT_EXAM,
    AI_TEACHER_CLASS,
    _float,
    _published_grades_for_assignment,
    _student_course_chart_data,
    _teacher_class_chart_data,
)
from app.utils.audit import write_audit_log


ROOT = Path(__file__).resolve().parents[2]
DEFAULT_PROMPT_PATH = ROOT / "app" / "prompts" / "exam_analysis.yaml"
ALLOWED_EXTENSIONS = {".pdf", ".jpg", ".jpeg", ".png", ".docx"}
MAX_FILE_BYTES = 20 * 1024 * 1024


class ExamAnalysisError(ValueError):
    pass


@dataclass
class ExamAnalysisSettings:
    api_base_url: str
    api_key: str
    model_name: str
    timeout_seconds: int
    max_tokens: int
    max_pages: int
    max_text_chars: int
    prompt_yaml: str

    @classmethod
    def from_env(cls):
        return cls(
            api_base_url=os.getenv("AI_API_BASE_URL", "").strip(),
            api_key=os.getenv("AI_API_KEY", "").strip(),
            model_name=os.getenv("VISION_MODEL_NAME", os.getenv("MODEL_NAME", "")).strip(),
            timeout_seconds=int(os.getenv("VISION_TIMEOUT_SECONDS", "90")),
            max_tokens=int(os.getenv("VISION_MAX_TOKENS", "1200")),
            max_pages=int(os.getenv("VISION_MAX_PAGES", "12")),
            max_text_chars=int(os.getenv("VISION_MAX_TEXT_CHARS", "16000")),
            prompt_yaml=os.getenv("EXAM_ANALYSIS_PROMPT_YAML", str(DEFAULT_PROMPT_PATH)).strip(),
        )


class MockExamAnalyzer:
    call_type = "exam_analysis_mock"

    def analyze(self, _path, _ext, course_name, exam_name, _student):
        return {
            "knowledge_errors": [
                {"knowledge_point": f"{course_name}核心概念", "error_count": 2},
                {"knowledge_point": "业务建模与关系分析", "error_count": 1},
            ],
            "summary": f"本次{exam_name}显示核心概念和业务建模仍需巩固。建议按失分题重新梳理概念边界，再用一份小型案例复画业务流程与数据关系，并对照评分要点完成一次自检。",
        }


class QwenExamAnalyzer:
    call_type = "exam_analysis"

    def __init__(self, settings=None):
        self.settings = settings or ExamAnalysisSettings.from_env()

    def analyze(self, path, ext, course_name, exam_name, student):
        if not self.settings.api_base_url:
            raise ExamAnalysisError("AI_API_BASE_URL 未配置。")
        if not self.settings.model_name:
            raise ExamAnalysisError("VISION_MODEL_NAME 未配置。")
        prompt_pack = _read_prompt_pack(self.settings.prompt_yaml)
        prompt = prompt_pack["user_template"].format(
            course_name=course_name,
            exam_name=exam_name,
        )
        content = [{"type": "text", "text": prompt}]
        content.extend(self._file_content(path, ext, student))
        body = {
            "model": self.settings.model_name,
            "messages": [
                {"role": "system", "content": prompt_pack["system"]},
                {"role": "user", "content": content},
            ],
            "temperature": 0.1,
            "max_tokens": self.settings.max_tokens,
        }
        response = self._post_json(body)
        text = self._extract_text(response)
        return _parse_result(text)

    def _file_content(self, path, ext, student):
        if ext == ".docx":
            text, images = _extract_docx(path)
            text = _remove_identity(text, student)[: self.settings.max_text_chars]
            parts = [{"type": "text", "text": "以下是试卷提取文本：\n" + text}]
            parts.extend(_image_part(data, suffix) for data, suffix in images[: self.settings.max_pages])
            return parts
        if ext == ".pdf":
            return [_image_part(data, ".png") for data in _render_pdf(path, self.settings.max_pages)]
        return [_image_part(path.read_bytes(), ext)]

    def _post_json(self, body):
        base = self.settings.api_base_url.rstrip("/")
        url = base if base.endswith("/chat/completions") else f"{base}/chat/completions"
        headers = {"Content-Type": "application/json"}
        if self.settings.api_key:
            headers["Authorization"] = f"Bearer {self.settings.api_key}"
        req = request.Request(
            url,
            data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
            headers=headers,
            method="POST",
        )
        try:
            with request.urlopen(req, timeout=self.settings.timeout_seconds) as response:
                return json.loads(response.read().decode("utf-8"))
        except error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="ignore")[:240]
            raise ExamAnalysisError(f"千问试卷识别失败（HTTP {exc.code}）：{detail}") from exc
        except Exception as exc:
            raise ExamAnalysisError(f"千问试卷识别失败：{exc}") from exc

    @staticmethod
    def _extract_text(response):
        try:
            content = response["choices"][0]["message"]["content"]
            if isinstance(content, list):
                content = "".join(
                    item.get("text", "") if isinstance(item, dict) else str(item)
                    for item in content
                )
            return str(content).strip()
        except Exception as exc:
            raise ExamAnalysisError("千问返回了无法识别的响应格式。") from exc


def exam_upload_rows(assignment):
    grades = {
        grade.student_id: grade
        for grade in Grade.query.filter_by(assignment_id=assignment.assignment_id).all()
    }
    rows = []
    for student in assignment_students(assignment):
        grade = grades.get(student.student_id)
        record_count = (
            KnowledgeErrorRecord.query.filter_by(grade_id=grade.grade_id).count()
            if grade
            else 0
        )
        analysis_ready = bool(
            AIReport.query.filter_by(
                report_type=AI_STUDENT_EXAM,
                student_id=student.student_id,
                course_id=assignment.course_id,
                semester_id=assignment.semester_id,
                generate_status="success",
            ).first()
        )
        rows.append(
            {
                "student": student,
                "grade": grade,
                "record_count": record_count,
                "analysis_ready": analysis_ready,
            }
        )
    return rows


def get_exam_upload_target(assignment, student_id):
    student = next(
        (item for item in assignment_students(assignment) if item.student_id == student_id),
        None,
    )
    if not student:
        raise ExamAnalysisError("该学生不属于此授课任务或未修读该课程。")
    grade = Grade.query.filter_by(
        assignment_id=assignment.assignment_id,
        student_id=student.student_id,
    ).first()
    return student, grade


def upload_student_exam(assignment, student, grade, file_storage, teacher, analyzer=None):
    if assignment.teacher_id != teacher.teacher_id:
        raise ExamAnalysisError("无权上传该授课任务的试卷。")
    if not file_storage or not file_storage.filename:
        raise ExamAnalysisError("请选择试卷文件。")
    ext = Path(file_storage.filename).suffix.lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise ExamAnalysisError("仅支持 PDF、JPG、PNG 和 DOCX。")
    data = file_storage.read()
    if not data:
        raise ExamAnalysisError("上传文件为空。")
    if len(data) > MAX_FILE_BYTES:
        raise ExamAnalysisError("文件超过 20MB。")
    _validate_file_signature(ext, data)

    upload_dir = Path(tempfile.gettempdir()) / "student_grade_system_exam_uploads"
    upload_dir.mkdir(parents=True, exist_ok=True)
    upload_path = upload_dir / f"{uuid.uuid4().hex}{ext}"
    upload_path.write_bytes(data)
    exam_name = f"{assignment.semester.semester_name}{assignment.course.course_name}考试"
    analyzer = analyzer or _get_analyzer()

    try:
        result = analyzer.analyze(
            upload_path,
            ext,
            assignment.course.course_name,
            exam_name,
            student,
        )
        errors = result["knowledge_errors"]
        summary = result["summary"]
    except Exception as exc:
        try:
            _clear_student_analysis(assignment, student, grade)
            _write_analysis_log(
                assignment,
                "failed",
                analyzer,
                failure_reason=str(exc)[:255],
            )
            write_audit_log(
                "teacher_upload_exam_file",
                "failed",
                "学生试卷解析失败",
                object_type="StudentExam",
                object_id=f"{assignment.assignment_id}:{student.student_id}",
                user=teacher.user,
            )
            db.session.commit()
        except Exception:
            db.session.rollback()
        _try_regenerate_teacher_report(assignment, teacher)
        raise ExamAnalysisError("试卷解析失败，当前按“暂未上传试卷”处理。") from exc
    finally:
        upload_path.unlink(missing_ok=True)

    try:
        if grade is None:
            grade = Grade(
                student_id=student.student_id,
                assignment_id=assignment.assignment_id,
                grade_status=GRADE_STATUS_DRAFT,
            )
            db.session.add(grade)
            db.session.flush()

        KnowledgeErrorRecord.query.filter_by(grade_id=grade.grade_id).delete(
            synchronize_session=False
        )
        AIReport.query.filter_by(
            report_type=AI_STUDENT_EXAM,
            student_id=student.student_id,
            course_id=assignment.course_id,
            semester_id=assignment.semester_id,
        ).delete(synchronize_session=False)
        for item in errors:
            db.session.add(
                KnowledgeErrorRecord(
                    grade_id=grade.grade_id,
                    student_id=student.student_id,
                    course_id=assignment.course_id,
                    exam_name=exam_name,
                    knowledge_point=item["knowledge_point"],
                    error_count=item["error_count"],
                )
            )
        db.session.add(
            AIReport(
                owner_role="student",
                report_type=AI_STUDENT_EXAM,
                student_id=student.student_id,
                class_id=assignment.class_id,
                course_id=assignment.course_id,
                semester_id=assignment.semester_id,
                report_content=summary,
                generate_status="success",
                generated_at=datetime.utcnow(),
            )
        )
        _write_analysis_log(assignment, "success", analyzer, field_count=len(errors))
        write_audit_log(
            "teacher_upload_exam_file",
            "success",
            "上传学生试卷并生成知识点错误分析",
            object_type="StudentExam",
            object_id=f"{assignment.assignment_id}:{student.student_id}",
            user=teacher.user,
            new_value={"records": len(errors)},
        )
        db.session.commit()
    except Exception as exc:
        db.session.rollback()
        raise ExamAnalysisError("试卷已解析，但分析结果保存失败，请稍后重试。") from exc

    _try_regenerate_teacher_report(assignment, teacher)
    return len(errors)


def _clear_student_analysis(assignment, student, grade):
    if grade:
        KnowledgeErrorRecord.query.filter_by(grade_id=grade.grade_id).delete(
            synchronize_session=False
        )
    AIReport.query.filter_by(
        report_type=AI_STUDENT_EXAM,
        student_id=student.student_id,
        course_id=assignment.course_id,
        semester_id=assignment.semester_id,
    ).delete(synchronize_session=False)


def _regenerate_teacher_report(assignment):
    grades = _published_grades_for_assignment(assignment)
    payload = _teacher_class_chart_data(assignment, grades)
    payload.update(
        {
            "course_id": assignment.course_id,
            "class_size": len(grades),
            "average_score": _float(
                sum((grade.total_score or 0) for grade in grades) / len(grades)
            )
            if grades
            else 0,
        }
    )
    service = MockAiService() if current_app.config.get("TESTING") else RealAiService(AiSettings.from_env())
    try:
        content = service.generate(AI_TEACHER_CLASS, payload)
        status = "success"
        failure_reason = None
    except Exception as exc:
        content = None
        status = "failed"
        failure_reason = str(exc)[:255]
    db.session.add(
        AIReport(
            owner_role="teacher",
            report_type=AI_TEACHER_CLASS,
            teacher_id=assignment.teacher_id,
            class_id=assignment.class_id,
            course_id=assignment.course_id,
            semester_id=assignment.semester_id,
            report_content=content,
            generate_status=status,
            generated_at=datetime.utcnow(),
        )
    )
    db.session.add(
        AICallLog(
            call_type=getattr(service, "call_type", "llm_api"),
            report_type=AI_TEACHER_CLASS,
            status=status,
            failure_reason=failure_reason,
            course_id=assignment.course_id,
            class_size=len(grades),
            field_count=len(payload),
            retry_count=0,
            task_id=uuid.uuid4().hex,
        )
    )
    db.session.commit()


def _try_regenerate_teacher_report(assignment, teacher):
    assignment_id = assignment.assignment_id
    course_id = assignment.course_id
    try:
        _regenerate_teacher_report(assignment)
        return True
    except Exception as exc:
        db.session.rollback()
        try:
            db.session.add(
                AICallLog(
                    call_type="llm_api",
                    report_type=AI_TEACHER_CLASS,
                    status="failed",
                    failure_reason=str(exc)[:255],
                    course_id=course_id,
                    class_size=None,
                    field_count=0,
                    retry_count=0,
                    task_id=uuid.uuid4().hex,
                )
            )
            write_audit_log(
                "generate_ai_report",
                "failed",
                "学生试卷已保存，但教师班级 AI 报告更新失败。",
                object_type="TeachingAssignment",
                object_id=str(assignment_id),
                user=teacher.user,
            )
            db.session.commit()
        except Exception:
            db.session.rollback()
        return False


def _get_analyzer():
    if current_app.config.get("TESTING"):
        return MockExamAnalyzer()
    return QwenExamAnalyzer()


def _write_analysis_log(assignment, status, analyzer, failure_reason=None, field_count=0):
    db.session.add(
        AICallLog(
            call_type=getattr(analyzer, "call_type", "exam_analysis"),
            report_type="exam_analysis",
            status=status,
            failure_reason=failure_reason,
            course_id=assignment.course_id,
            class_size=1,
            field_count=field_count,
            retry_count=0,
            task_id=uuid.uuid4().hex,
        )
    )


def _parse_result(text):
    cleaned = text.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned)
        cleaned = re.sub(r"\s*```$", "", cleaned)
    try:
        payload = json.loads(cleaned)
    except json.JSONDecodeError as exc:
        raise ExamAnalysisError("千问未返回有效的结构化试卷分析。") from exc
    raw_errors = payload.get("knowledge_errors")
    summary = str(payload.get("summary", "")).strip()
    if not isinstance(raw_errors, list) or not summary:
        raise ExamAnalysisError("千问试卷分析缺少知识点或总结。")
    normalized = []
    for item in raw_errors[:20]:
        if not isinstance(item, dict):
            continue
        name = str(item.get("knowledge_point", "")).strip()[:150]
        try:
            count = int(item.get("error_count", 0))
        except (TypeError, ValueError):
            continue
        if name and 1 <= count <= 99:
            normalized.append({"knowledge_point": name, "error_count": count})
    return {"knowledge_errors": normalized, "summary": summary[:1000]}


def _remove_identity(text, student):
    cleaned = text.replace(student.student_no, "[学号已移除]")
    if student.name:
        cleaned = cleaned.replace(student.name, "[姓名已移除]")
    return cleaned


def _extract_docx(path):
    namespace = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
    with zipfile.ZipFile(path) as archive:
        root = ElementTree.fromstring(archive.read("word/document.xml"))
        paragraphs = []
        for paragraph in root.findall(".//w:p", namespace):
            text = "".join(
                node.text or "" for node in paragraph.findall(".//w:t", namespace)
            ).strip()
            if text:
                paragraphs.append(text)
        images = []
        for name in archive.namelist():
            if not name.startswith("word/media/"):
                continue
            suffix = Path(name).suffix.lower()
            if suffix in {".png", ".jpg", ".jpeg"}:
                images.append((archive.read(name), suffix))
    text = "\n".join(paragraphs).strip()
    if not text and not images:
        raise ExamAnalysisError("DOCX 中未识别到可分析内容。")
    return text, images


def _render_pdf(path, max_pages):
    try:
        import fitz
    except ImportError as exc:
        raise ExamAnalysisError("服务器尚未安装 PDF 解析组件。") from exc
    images = []
    document = fitz.open(path)
    try:
        for page in document[:max_pages]:
            pixmap = page.get_pixmap(matrix=fitz.Matrix(1.6, 1.6), alpha=False)
            images.append(pixmap.tobytes("png"))
    finally:
        document.close()
    if not images:
        raise ExamAnalysisError("PDF 中未识别到可分析页面。")
    return images


def _image_part(data, suffix):
    mime = mimetypes.types_map.get(suffix.lower(), "image/jpeg")
    encoded = base64.b64encode(data).decode("ascii")
    return {
        "type": "image_url",
        "image_url": {"url": f"data:{mime};base64,{encoded}"},
    }


def _validate_file_signature(ext, data):
    if ext == ".docx":
        if not zipfile.is_zipfile(BytesIO(data)):
            raise ExamAnalysisError("DOCX 文件已损坏或格式不正确。")
        try:
            with zipfile.ZipFile(BytesIO(data)) as archive:
                if "word/document.xml" not in archive.namelist():
                    raise ExamAnalysisError("DOCX 文件缺少正文内容。")
        except zipfile.BadZipFile as exc:
            raise ExamAnalysisError("DOCX 文件已损坏或格式不正确。") from exc
        return
    if ext == ".pdf" and not data.startswith(b"%PDF-"):
        raise ExamAnalysisError("PDF 文件已损坏或格式不正确。")
    if ext == ".png" and not data.startswith(b"\x89PNG\r\n\x1a\n"):
        raise ExamAnalysisError("PNG 文件已损坏或格式不正确。")
    if ext in {".jpg", ".jpeg"} and not (
        data.startswith(b"\xff\xd8") and data.rstrip().endswith(b"\xff\xd9")
    ):
        raise ExamAnalysisError("JPG 文件已损坏或格式不正确。")
