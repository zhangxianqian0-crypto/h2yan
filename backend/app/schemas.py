import re
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, strict=True)


class Create(Strict):
    description: str = Field(min_length=1, max_length=2000)
    mode: Literal["demo", "real", "aihubmix"]


class LocalCreate(Strict):
    description: str = Field(min_length=1, max_length=2000)
    name: str = Field(default="", max_length=120, pattern=r"^[^\x00-\x1f]*$")

    def title(self):
        if self.name:
            return self.name
        label = re.search(
            r"(?:项目名称|项目名|工程名称)\s*(?:[：:]|为|是)\s*([^，,。；;、\n\r]+)|《([^》\n]+)》",
            self.description,
        )
        if label:
            title = (label[1] or label[2]).strip(" 《》“”")
        else:
            first = re.split(r"[，,。；;、\n\r]", self.description, 1)[0]
            first = re.sub(
                r"^(?:请)?(?:帮我)?(?:为|拟建设?|拟研究|建设|编制)", "", first
            )
            project = re.match(r"(.+?(?:项目|工程))", first)
            title = project[1] if project else first[:32]
        return " ".join(title.split())[:120] or "未命名报告"


class Generate(Strict):
    consent: bool = False
    allow_cross_border: bool = False


class GenerateOutline(Generate):
    local_sources: list[str] = Field(default_factory=list)
    authorized_hub_text: bool = False
    expected_description: str | None = Field(
        default=None, min_length=1, max_length=2000
    )


Line = Annotated[
    str, StringConstraints(min_length=1, max_length=160, pattern=r"^[^\r\n\x00-\x1f]+$")
]


class Info(Strict):
    name: Line
    client: Line
    location: Line
    scale: Line
    technology: Line


class Chapter(Strict):
    title: Line
    items: list[Line] = Field(min_length=3, max_length=5)


class Outline(Strict):
    info: Info
    chapters: list[Chapter] = Field(min_length=9, max_length=9)


# Manual revisions are not model output. Keep the initial Outline and Body strict.
class EditedChapter(Strict):
    title: Line
    items: list[Line] = Field(min_length=1, max_length=20)


class EditedOutline(Strict):
    info: Info
    chapters: list[EditedChapter] = Field(min_length=9, max_length=9)


class OutlineEdit(Strict):
    revision: int = Field(ge=0)
    chapters: list[EditedChapter] = Field(min_length=9, max_length=9)


class Summary(BaseModel):
    outline_locked: bool = False
    name: str = "未命名报告"
    writing: str | None = None
    id: str
    description: str
    created: str
    mode: Literal["demo", "real", "aihubmix"]
    status: Literal["draft", "running", "ready", "failed"]


class Report(Summary):
    internal_text: bool = False
    source_ids: list[str] = Field(default_factory=list)
    local_outline: bool = False
    workspace_hub: bool = False
    revision: int = 0
    result: Outline | EditedOutline | None = None
    error: str | None = None


class Failure(Exception):
    def __init__(self, code, message, status=400):
        self.code, self.message, self.status = code, message, status
        super().__init__(code)

    def body(self):
        return {"error": {"code": self.code, "message": self.message}}


class ChapterConsent(Generate):
    local_sources: list[str] = Field(default_factory=list)
    authorized_hub_chapters: bool = False
    expected_count: int | None = Field(default=None, ge=1, le=9)
    revision: int = Field(default=0, ge=0)


class Approve(ChapterConsent):
    revision: int = Field(default=0, ge=0)
    confirmed: bool
    simulate_failure: bool = False


class Retry(ChapterConsent):
    version: int | None = Field(default=None, ge=0)
    attempt: int = Field(ge=1)
    rewrite: bool = False


class Accept(Strict):
    version: int = Field(ge=1)
    action: Literal["confirm", "next"]


class LocalBody(Strict):
    paragraphs: list[
        Annotated[str, StringConstraints(min_length=1, max_length=3000)]
    ] = Field(min_length=1, max_length=20)


class Body(Strict):
    paragraphs: list[
        Annotated[str, StringConstraints(min_length=1, max_length=3000)]
    ] = Field(min_length=3, max_length=5)


class ManualEdit(LocalBody):
    version: int = Field(ge=1)


class Version(LocalBody):
    edited: bool = False
    version: int
    created: str


class WorkItem(BaseModel):
    edited: bool = False
    n: int
    title: str
    state: Literal["queued", "running", "done", "failed"]
    attempt: int
    version: int
    accepted: bool
    error: str | None
    paragraphs: list[str]


class Progress(BaseModel):
    confirmed: str | None
    state: Literal["unconfirmed", "generating", "complete"]
    completed: int
    failed: int
    adopted: int
    rate: float | None
    chapters: list[WorkItem]
