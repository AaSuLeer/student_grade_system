"""Generate a conventional graded exam as a DOCX file."""

from pathlib import Path

from docx import Document
from docx.enum.section import WD_SECTION
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt


ROOT = Path(__file__).resolve().parents[2]
OUTPUT_DIR = ROOT / "试卷"
OUTPUT_PATH = OUTPUT_DIR / "信息系统分析与设计期末考试.docx"


QUESTIONS = [
    {
        "title": "一、简答题（20 分）",
        "question": (
            "某连锁书店准备建设图书进销存信息系统。请说明系统分析阶段的主要任务，"
            "并列出至少四类需要调查的业务信息。"
        ),
        "answer": (
            "系统分析阶段首先了解书店当前的采购、入库、销售和盘点流程，再找出重复登记、"
            "库存不准确和补货不及时等问题，最后形成新系统需求。需要调查的信息包括组织结构、"
            "岗位职责、业务单据、处理流程、库存数据、用户需求和现有设备条件。"
        ),
        "score": "18",
    },
    {
        "title": "二、业务流程与数据流分析题（25 分）",
        "question": (
            "书店门店每天将销售记录上传给总部。总部根据库存量和安全库存生成补货建议，"
            "经采购员确认后向供应商发出采购订单。请描述该业务的一层数据流图应包含的外部实体、"
            "处理过程、数据存储和主要数据流。"
        ),
        "answer": (
            "外部实体包括门店、供应商和采购员。处理过程包括接收销售记录、更新库存、"
            "计算补货需求和生成采购订单。数据存储包括销售记录库、库存库、图书资料库和采购订单库。"
            "主要数据流为门店销售记录进入系统，系统更新库存并形成补货建议，采购员确认后生成订单，"
            "订单发送给供应商，供应商返回供货信息。"
        ),
        "score": "21",
    },
    {
        "title": "三、用例分析题（20 分）",
        "question": (
            "围绕“办理会员退货”业务，写出一个用例规约，内容至少包括参与者、前置条件、"
            "基本事件流、一个异常事件流和后置条件。"
        ),
        "answer": (
            "参与者为收银员和会员。前置条件是会员已经登录，商品存在有效销售记录并且未超过退货期限。"
            "基本事件流：收银员扫描销售小票和商品；系统核对销售记录；系统计算退款金额；"
            "收银员确认退货；系统登记退货并更新库存；系统原路退款。异常事件流：如果商品超过退货期限，"
            "系统提示不能退货并结束业务。后置条件是退货记录已保存，库存数量增加，退款结果被记录。"
        ),
        "score": "17",
    },
    {
        "title": "四、数据模型设计题（20 分）",
        "question": (
            "为书店进销存系统设计概念数据模型。至少给出图书、供应商、采购订单、"
            "采购明细、门店和库存六个实体，并说明它们之间的主要联系和联系类型。"
        ),
        "answer": (
            "供应商与采购订单是一对多联系，一个供应商可以对应多个采购订单。采购订单与图书是多对多联系，"
            "通过采购明细实体分解；采购订单与采购明细是一对多，图书与采购明细是一对多。"
            "门店与图书也是多对多联系，通过库存实体分解；门店与库存是一对多，图书与库存是一对多。"
            "库存实体保存门店编号、图书编号、现存数量和安全库存量。"
        ),
        "score": "18",
    },
    {
        "title": "五、系统设计题（15 分）",
        "question": (
            "书店总部要求系统支持多个门店并发使用。请从系统结构、权限控制、数据完整性、"
            "备份恢复和性能五个方面提出设计措施。"
        ),
        "answer": (
            "系统采用浏览器/服务器结构，由统一应用服务访问数据库。根据总部管理员、采购员、"
            "门店经理和收银员设置角色权限，并限制用户只能访问所属门店的数据。"
            "数据库设置主键、外键、唯一约束和事务，避免库存出现不一致。每天自动备份数据库并定期验证恢复。"
            "对图书编码、门店编号和销售时间建立索引，销售明细按日期归档，以提高查询速度。"
        ),
        "score": "14",
    },
]


def set_run_font(run, size=11, bold=False):
    run.font.name = "宋体"
    run._element.get_or_add_rPr().rFonts.set(qn("w:eastAsia"), "宋体")
    run._element.get_or_add_rPr().rFonts.set(qn("w:ascii"), "Times New Roman")
    run._element.get_or_add_rPr().rFonts.set(qn("w:hAnsi"), "Times New Roman")
    run.font.size = Pt(size)
    run.bold = bold


def set_cell_margins(cell, top=80, start=100, bottom=80, end=100):
    tc = cell._tc
    tc_pr = tc.get_or_add_tcPr()
    tc_mar = tc_pr.first_child_found_in("w:tcMar")
    if tc_mar is None:
        tc_mar = OxmlElement("w:tcMar")
        tc_pr.append(tc_mar)
    for margin, value in (("top", top), ("start", start), ("bottom", bottom), ("end", end)):
        node = tc_mar.find(qn(f"w:{margin}"))
        if node is None:
            node = OxmlElement(f"w:{margin}")
            tc_mar.append(node)
        node.set(qn("w:w"), str(value))
        node.set(qn("w:type"), "dxa")


def add_labeled_paragraph(document, label, text, space_after=5):
    paragraph = document.add_paragraph()
    paragraph.paragraph_format.first_line_indent = Cm(0)
    paragraph.paragraph_format.line_spacing = 1.5
    paragraph.paragraph_format.space_after = Pt(space_after)
    label_run = paragraph.add_run(label)
    set_run_font(label_run, size=11, bold=True)
    text_run = paragraph.add_run(text)
    set_run_font(text_run, size=11)
    return paragraph


def build_exam():
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    document = Document()
    section = document.sections[0]
    section.page_width = Cm(21)
    section.page_height = Cm(29.7)
    section.top_margin = Cm(2)
    section.bottom_margin = Cm(2)
    section.left_margin = Cm(2.2)
    section.right_margin = Cm(2.2)
    section.header_distance = Cm(1.25)
    section.footer_distance = Cm(1.25)

    normal = document.styles["Normal"]
    normal.font.name = "宋体"
    normal._element.rPr.rFonts.set(qn("w:eastAsia"), "宋体")
    normal.font.size = Pt(11)
    normal.paragraph_format.line_spacing = 1.5
    normal.paragraph_format.space_after = Pt(5)

    title = document.add_paragraph()
    title.alignment = WD_ALIGN_PARAGRAPH.CENTER
    title.paragraph_format.space_before = Pt(0)
    title.paragraph_format.space_after = Pt(14)
    run = title.add_run("信息系统分析与设计期末考试")
    set_run_font(run, size=18, bold=True)

    info = document.add_table(rows=1, cols=4)
    info.autofit = False
    widths = [Cm(2), Cm(5.8), Cm(2), Cm(5.8)]
    labels = ["姓名", "张明", "学号", "092301101"]
    for index, cell in enumerate(info.rows[0].cells):
        cell.width = widths[index]
        set_cell_margins(cell)
        paragraph = cell.paragraphs[0]
        paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
        paragraph.paragraph_format.space_after = Pt(0)
        value_run = paragraph.add_run(labels[index])
        set_run_font(value_run, size=10.5, bold=index % 2 == 0)

    document.add_paragraph().paragraph_format.space_after = Pt(0)

    for index, item in enumerate(QUESTIONS):
        heading = document.add_paragraph()
        heading.paragraph_format.keep_with_next = True
        heading.paragraph_format.space_before = Pt(9)
        heading.paragraph_format.space_after = Pt(5)
        heading_run = heading.add_run(item["title"])
        set_run_font(heading_run, size=12, bold=True)

        add_labeled_paragraph(document, "题目：", item["question"])
        add_labeled_paragraph(document, "学生回答：", item["answer"])

        score = document.add_paragraph()
        score.alignment = WD_ALIGN_PARAGRAPH.RIGHT
        score.paragraph_format.space_before = Pt(1)
        score.paragraph_format.space_after = Pt(8)
        score_run = score.add_run(f"得分：{item['score']} 分")
        set_run_font(score_run, size=11, bold=True)

        if index == 2:
            document.add_section(WD_SECTION.NEW_PAGE)

    document.core_properties.title = "信息系统分析与设计期末考试"
    document.core_properties.subject = "已作答并评分的课程考试"
    document.core_properties.author = ""
    document.core_properties.keywords = ""
    document.save(OUTPUT_PATH)
    print(OUTPUT_PATH)


if __name__ == "__main__":
    build_exam()
