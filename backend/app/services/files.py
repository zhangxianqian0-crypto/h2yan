"""Extract text locally. Only server-generated paths are ever opened."""

import logging
import re
import subprocess
import unicodedata
import zipfile
from pathlib import Path
from urllib.parse import unquote

import olefile
from docx import Document
from docx.table import Table
from pypdf import PdfReader

from ..schemas import Failure

LIMIT = 50 * 1024 * 1024
logging.getLogger("pypdf").setLevel(logging.CRITICAL)


def filename(raw):
    name = unicodedata.normalize("NFC", unquote(raw))
    kind = Path(name).suffix.lower().lstrip(".")
    if (
        kind not in {"pdf", "docx", "doc", "txt"}
        or len(name) > 160
        or name.startswith(".")
        or name != name.strip()
        or re.search(r'[/\\:*?"<>|]', name)
        or any(unicodedata.category(c).startswith("C") for c in name)
    ):
        raise Failure("NAME", "请使用安全的 PDF、DOCX、DOC 或 TXT 文件名。", 422)
    return name, kind


def check(path, kind):
    try:
        with path.open("rb") as f:
            head = f.read(1024)
        if not head:
            raise ValueError()
        if kind == "pdf":
            if not head.startswith(b"%PDF-"):
                raise ValueError()
        elif kind == "docx":
            if not head.startswith(b"PK\x03\x04"):
                raise ValueError()
            with zipfile.ZipFile(path) as z:
                names = z.namelist()
                if (
                    len(names) > 4096
                    or len(set(names)) != len(names)
                    or not {
                        "[Content_Types].xml",
                        "word/document.xml",
                        "_rels/.rels",
                    }.issubset(names)
                    or any(
                        name.startswith("/")
                        or ".." in name.split("/")
                        or "vbaProject" in name
                        for name in names
                    )
                    or sum(item.file_size for item in z.infolist()) > 100 * 1024 * 1024
                    or any(item.flag_bits & 1 for item in z.infolist())
                ):
                    raise ValueError()
        elif kind == "doc":
            with olefile.OleFileIO(str(path)) as doc:
                if not doc.exists("WordDocument") or any(
                    "VBA" in key for key in doc.listdir()
                ):
                    raise ValueError()
        elif (
            not head.startswith((b"\xff\xfe", b"\xfe\xff")) and b"\x00" in head
        ) or head.startswith((b"%PDF", b"PK\x03\x04", b"MZ", b"{\\rtf", b"\xd0\xcf")):
            raise ValueError()
    except Exception:  # noqa: BLE001 - normalize untrusted parser errors
        raise Failure(
            "TYPE", "文件内容与格式不符，或文件损坏、加密、含宏或解压后过大。", 422
        ) from None


def plain(path, kind):
    if kind == "docx":
        words = []
        for part in Document(path).iter_inner_content():
            if isinstance(part, Table):
                words.extend("　".join(c.text for c in row.cells) for row in part.rows)
            else:
                words.append(part.text)
        return "\n".join(words)
    if kind == "doc":
        profile = (
            '(version 1)(allow default)(deny network*)(deny file-write*)(deny file-read-data (subpath "'
            + str(Path.home())
            + '"))'
        )
        with path.open("rb") as f:
            p = subprocess.run(
                [
                    "/usr/bin/sandbox-exec",
                    "-p",
                    profile,
                    "/usr/bin/textutil",
                    "-convert",
                    "txt",
                    "-format",
                    "doc",
                    "-stdin",
                    "-stdout",
                    "-noload",
                    "-nostore",
                ],
                stdin=f,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                timeout=25,
                check=True,
                env={"PATH": "/usr/bin:/bin", "HOME": "/var/empty"},
            )
        return p.stdout.decode()
    data = path.read_bytes()
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        return data.decode("utf-16")
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("gb18030")


def pages(path, kind):
    def clean(s):
        return "\n".join(line.strip() for line in s.splitlines() if line.strip())

    if kind == "pdf":
        pdf = PdfReader(path)
        if pdf.is_encrypted:
            raise Failure("LOCKED", "PDF 已加密，请解密后重传。", 422)
        result = [clean(page.extract_text() or "") for page in pdf.pages]
    else:
        value = clean(plain(path, kind))
        if any(ord(c) < 32 and c not in "\n\t" for c in value):
            raise ValueError()
        result = [value[i : i + 1800] for i in range(0, len(value), 1800)]
    if not any(result):
        raise Failure("EMPTY", "未提取到文字。扫描件请先识别文字再上传。", 422)
    return result


def blocks(value):
    start = 0
    while start < len(value):
        end = min(start + 750, len(value))
        if end < len(value):
            point = max(value.rfind(k, start + 500, end) for k in "。！？\n")
            if point >= 0:
                end = point + 1
        if value[start:end].strip():
            yield value[start:end].strip()
        if end == len(value):
            break
        start = end - 50
