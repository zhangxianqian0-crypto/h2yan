import json
import re

from pydantic import ValidationError

from ..schemas import Failure, Info, Outline

TITLES = [
    "总论",
    "项目背景及必要性",
    "市场分析与预测",
    "建设方案与技术方案",
    "环境保护与安全生产",
    "投资估算与资金筹措",
    "财务评价",
    "风险分析与对策",
    "结论与建议",
]
MISSING = "待补充"
LABELS = {
    "name": "项目名称",
    "client": "客户",
    "location": "地点",
    "scale": "规模",
    "technology": "技术路线",
}


def parse(raw, description):
    lines = [
        s.strip()
        for s in raw.strip().splitlines()
        if s.strip() and not s.strip().startswith("```")
    ]
    try:
        info = Info.model_validate_json(lines[0])
    except (ValidationError, IndexError):
        raise Failure("FORMAT", "提取字段不完整，请重试。") from None
    fields = info.model_dump()
    if any(v != MISSING and v not in description for v in fields.values()):
        raise Failure("UNGROUNDED", "项目字段与输入不一致，未保存本次结果。")
    chapters = []
    for line in lines[1:]:
        line = line.replace("**", "").strip()
        name = re.sub(
            r"^(?:#\s*)?(?:第[一二三四五六七八九\d]+章|[一二三四五六七八九\d]+[、.．])?\s*[：:]?\s*",
            "",
            line,
        )
        if name in TITLES:
            chapters.append({"title": name, "items": []})
            continue
        item = re.sub(
            r"^(?:#{2,4}\s*|[-*•]\s*|\d+(?:[.．]\d+)+[.、]?\s*|[（(][一二三四五六七八九\d]+[）)]\s*)",
            "",
            line,
        )
        if not chapters or not item or item == line:
            raise Failure("FORMAT", "标题格式不完整，请重试。")
        if any(
            n not in re.findall(r"\d+(?:\.\d+)?", description)
            for n in re.findall(r"\d+(?:\.\d+)?", item)
        ):
            raise Failure("UNGROUNDED", "子标题含输入之外的数值，未采用。")
        chapters[-1]["items"].append(item)
    if [c["title"] for c in chapters] != TITLES:
        raise Failure("CHAPTERS", "固定九章缺失或顺序有误，未采用。")
    for c in chapters:
        count = len(c["items"])
        if not 3 <= count <= 5:
            raise Failure(
                "QUALITY",
                f"《{c['title']}》有 {count} 个子标题，应为 3–5 个。未自动重试。",
            )
        if len(set(c["items"])) != count:
            raise Failure("QUALITY", f"《{c['title']}》有重复子标题。未自动重试。")
    for idx, keys in [
        (0, ["name", "client"]),
        (3, ["technology", "location", "scale"]),
    ]:
        if any(fields[k] == MISSING for k in keys) and not any(
            MISSING in x for x in chapters[idx]["items"]
        ):
            raise Failure("QUALITY", f"《{TITLES[idx]}》缺少“待补充”标记。未自动重试。")
    try:
        return Outline(info=info, chapters=chapters)
    except ValidationError:
        raise Failure("FORMAT", "大纲结构不符合约定。") from None


def demo(description):
    def pick(pattern):
        m = re.search(pattern, description)
        return m.group(1) if m else MISSING

    info = Info(
        name=pick(r"(?:项目名称[：:]\s*|《)([^，。；、》\n]{2,60})")
        if re.search("项目名称[：:]|《", description)
        else pick(
            r"([\u4e00-\u9fa5]{1,8}(?:绿氢|制氢|储氢|加氢站|氢能)项目|绿氢项目|加氢站项目)"
        ),
        client=pick(
            r"(?:客户[：:]\s*|为)([^，。；\n]{2,36}?(?:公司|集团|企业|研究院))"
        ),
        location=pick(
            r"(内蒙古|宁夏|新疆|河北|甘肃|青海|山东|广东|上海|北京|江苏|浙江|四川|吉林|陕西|辽宁|山西|湖北|河南|云南|福建|黑龙江|安徽|广西|重庆|贵州|天津|江西|湖南|海南|西藏)"
        ),
        scale=pick(
            r"((?:年产|日产|规模为?)?\s*\d+(?:\.\d+)?\s*(?:万吨|千克|吨|MW|兆瓦|公斤|kg|Nm³/h))"
        ),
        technology=pick(
            r"(PEM电解水制氢|碱性电解水制氢|碱性电解水|质子交换膜电解水|电解水制氢|高压气态储氢|液氢储运|PEM|ALK)"
        ),
    )

    def label(key):
        return f"{LABELS[key]}（{getattr(info, key)}）"

    rows = [
        [label("name"), label("client"), "研究范围与编制依据"],
        ["项目建设背景", "区域能源发展条件", "项目建设必要性"],
        ["下游用氢需求", "目标市场与供需预测", "氢气交付与消纳条件"],
        [label("location"), label("scale"), label("technology"), "公用工程配套条件"],
        ["环境影响与治理措施", "氢气泄漏风险辨识", "安全管理与应急预案"],
        ["建设投资估算依据", "流动资金需求", "资金筹措方案"],
        ["收入与成本测算口径", "项目现金流分析", "财务敏感性分析"],
        ["技术与工程风险", "需求波动与价格风险", "风险应对措施"],
        ["可行性结论依据", "待核实的关键条件", "后续工作建议"],
    ]
    yield json.dumps(info.model_dump(), ensure_ascii=False) + "\n"
    for title, items in zip(TITLES, rows):
        yield "# " + title + "\n" + "".join("- " + it + "\n" for it in items)
