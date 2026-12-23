"""Convert a validated chapter snapshot to an editable Word report without a model."""

from io import BytesIO

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Mm, Pt, RGBColor
from pydantic import Field

from ..schemas import Info, Strict


class Section(Strict):
    n: int
    title: str
    version: int
    items: list[str]
    paragraphs: list[str]
    references: dict[int, str] = Field(default_factory=dict)


class FullText(Strict):
    linked: bool = False
    report_title: str = ""
    info: Info
    chapters: list[Section]
    characters: int
    label: str


def typeface(style, size, color, bold=False):
    font = style.font
    font.name = "Arial"
    font.size = Pt(size)
    font.bold = bold
    font.color.rgb = RGBColor.from_string(color)
    props = style.element.get_or_add_rPr()
    fonts = props.rFonts
    for attr in ("asciiTheme", "hAnsiTheme", "eastAsiaTheme"):
        fonts.attrib.pop(qn("w:" + attr), None)
    fonts.set(qn("w:eastAsia"), "PingFang SC" if bold else "Songti SC")
    for attr in ("spacing", "kern"):
        for el in props.findall(qn("w:" + attr)):
            props.remove(el)
    for el in style.element.get_or_add_pPr().findall(qn("w:pBdr")):
        el.getparent().remove(el)


def render(data: FullText) -> bytes:
    doc = Document()
    page = doc.sections[0]
    page.page_width, page.page_height = Mm(210), Mm(297)
    page.left_margin = page.right_margin = Mm(25)
    page.top_margin, page.bottom_margin = Mm(24), Mm(23)
    page.header_distance = page.footer_distance = Mm(12)
    props = doc.core_properties
    props.title = data.report_title or data.info.name + "可行性研究报告"
    props.author = "氢研 · 氢能可研报告工作台"
    props.comments = ""
    props.last_modified_by = props.author
    for name, size, color, before, after in [
        ("Normal", 11.5, "233541", 0, 5),
        ("Title", 23, "000000", 0, 10),
        ("Heading 1", 19, "14364B", 0, 9),
        ("Heading 2", 13, "11685F", 9, 4),
        ("Header", 9, "536F7B", 0, 0),
        ("Footer", 9, "536F7B", 0, 0),
    ]:
        style = doc.styles[name]
        typeface(style, size, color, name in ("Title", "Heading 1", "Heading 2"))
        fmt = style.paragraph_format
        fmt.space_before = Pt(before)
        fmt.space_after = Pt(after)
        fmt.line_spacing = Pt(20 if name == "Normal" else size * 1.48)
        fmt.widow_control = True
        fmt.keep_with_next = name.startswith(("Title", "Heading"))
    header = page.header.paragraphs[0]
    header.add_run("氢能项目    /    可行性研究报告")
    footer = page.footer.paragraphs[0]
    footer.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    footer.add_run(data.label + "      /      ")
    field = OxmlElement("w:fldSimple")
    field.set(qn("w:instr"), "PAGE")
    footer._p.append(field)
    doc.add_paragraph(props.title, "Title")
    info = data.info
    intro = doc.add_paragraph(
        "建设地点　"
        + info.location
        + "　　技术路线　"
        + info.technology
        + "\n委托单位　"
        + info.client
        + "　　建设规模　"
        + info.scale
    )
    intro.paragraph_format.space_after = Pt(18)
    intro.paragraph_format.keep_with_next = True
    for ch in data.chapters:
        h = doc.add_heading(f"第{'一二三四五六七八九'[ch.n - 1]}章　{ch.title}", 1)
        h.paragraph_format.page_break_before = ch.n > 1
        for j, (item, paragraph) in enumerate(
            zip(ch.items, ch.paragraphs, strict=True), 1
        ):
            doc.add_heading(f"{ch.n}.{j}　{item}", 2)
            body = doc.add_paragraph(paragraph)
            if j in ch.references:
                body.add_run("　〔" + ch.references[j] + "〕").italic = True
            body.paragraph_format.first_line_indent = Pt(23)
            body.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
    out = BytesIO()
    doc.save(out)
    return out.getvalue()
