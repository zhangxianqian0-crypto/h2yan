"""Private library, durable jobs and source-scoped semantic search."""

import hashlib
import json
import os
import threading
from pathlib import Path
from typing import Literal
from uuid import uuid4

from fastapi import APIRouter, BackgroundTasks, Header, Request
from pydantic import Field

from .members import membership
from .repository import Repo, now
from .schemas import Failure, Report, Strict
from .services import files, local_model

INDEX_LOCK = threading.Lock()
JOBS = threading.Lock()


class Change(Strict):
    confirmed: bool
    revision: int = Field(ge=1)


class Entry(Strict):
    revision: int = 1
    replaces: str | None = None
    id: str
    name: str
    kind: str
    created: str
    size: int
    state: Literal["queued", "reading", "indexing", "ready", "failed"]
    pages: int
    error: str | None


class Search(Strict):
    text: str = Field(min_length=1, max_length=2000)


class Selection(Strict):
    ids: list[str]
    previous: list[str]


class Hit(Strict):
    id: str
    doc: str
    name: str
    kind: str
    page: int
    passage: str
    page_text: str


class Citation(Hit):
    n: int
    version: int
    section: int


def home(repo):
    owner = hashlib.sha256(repo.owner.encode()).hexdigest()
    directory = Path(repo.engine.url.database).parent / "library" / owner
    directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    return directory


def index(repo):
    os.environ["ANONYMIZED_TELEMETRY"] = "False"
    import chromadb

    with INDEX_LOCK:
        client = chromadb.PersistentClient(
            path=str(home(repo) / "vectors"),
            settings=chromadb.Settings(anonymized_telemetry=False),
        )
        return client.get_or_create_collection(
            "passages", embedding_function=None, metadata={"hnsw:space": "cosine"}
        )


def entries(repo, *, trash=False):
    with repo.engine.connect() as c:
        if trash:
            membership(c, repo.owner, manage=True)
        return [
            Entry(**r)
            for r in c.exec_driver_sql(
                "SELECT id,name,kind,created,size,state,pages,error,revision,replaces FROM library WHERE owner_id=? AND trashed=? ORDER BY rowid DESC",
                (repo.owner, int(trash)),
            ).mappings()
        ]


def check_change(c, owner, uid, change, *, restore=False, replacing=None):
    actor = membership(c, owner, manage=True)
    if not change.confirmed:
        raise Failure("CONFIRM", "请确认本次资料操作。", 403)
    row = c.exec_driver_sql(
        "SELECT revision,trashed,state FROM library WHERE owner_id=? AND id=?",
        (owner, uid),
    ).first()
    if not row:
        raise Failure("NOT_FOUND", "资料不可用。", 404)
    if row.revision != change.revision or row.trashed != int(restore):
        raise Failure("STALE", "资料已变化，请刷新后核对。", 409)
    if (
        row.state not in ("ready", "failed")
        or c.exec_driver_sql(
            "SELECT 1 FROM library WHERE owner_id=? AND replaces=? AND id!=? AND state IN ('queued','reading','indexing')",
            (owner, uid, replacing or ""),
        ).first()
    ):
        raise Failure("BUSY", "该文件正在处理，请稍候。", 409)
    if (
        not restore
        and c.exec_driver_sql(
            """SELECT 1 FROM drafts d,json_each(d.source_ids) j WHERE d.owner_id=? AND j.value=?
      UNION ALL SELECT 1 FROM reports r,json_each(r.source_ids) j WHERE r.owner_id=? AND j.value=? AND NOT EXISTS(SELECT 1 FROM approvals a WHERE a.report_id=r.id AND a.owner_id=r.owner_id) LIMIT 1""",
            (owner, uid, owner, uid),
        ).first()
    ):
        raise Failure("PINNED", "草稿或未定稿的大纲正在使用该资料，请先调整关联。", 409)
    return actor.revision


def archive(c, owner, uid, restore=False):
    c.exec_driver_sql(
        "UPDATE library SET trashed=?,revision=revision+1 WHERE owner_id=? AND id=?",
        (int(not restore), owner, uid),
    )


def finish_replacement(c, owner, uid):
    row = c.exec_driver_sql(
        "SELECT replaces,base_revision,actor_revision FROM library WHERE id=? AND owner_id=?",
        (uid, owner),
    ).one()
    if row.replaces:
        rev = check_change(
            c,
            owner,
            row.replaces,
            Change(confirmed=True, revision=row.base_revision),
            replacing=uid,
        )
        if rev != row.actor_revision:
            raise Failure("ROLE", "权限已变化，未覆盖旧文件。", 403)
        archive(c, owner, row.replaces)


def ingest(repo, uid, kind):
    with JOBS:
        with repo.engine.begin() as c:
            if not c.exec_driver_sql(
                "UPDATE library SET state='reading',error=NULL WHERE id=? AND owner_id=? AND state='queued'",
                (uid, repo.owner),
            ).rowcount:
                return
        msg = "解析失败，请检查文件是否损坏或含有可选文字。"
        try:
            path = home(repo) / uid
            files.check(path, kind)
            pages = files.pages(path, kind)
            rows = [
                (f"{uid}-{i}-{j}", repo.owner, uid, i, chunk, page)
                for i, page in enumerate(pages, 1)
                for j, chunk in enumerate(files.blocks(page))
            ]
            if not rows:
                raise ValueError()
            with repo.engine.begin() as c:
                c.exec_driver_sql(
                    "UPDATE library SET state='indexing',pages=? WHERE id=? AND owner_id=?",
                    (len(pages), uid, repo.owner),
                )
            msg = "资料处理失败，请稍后重试。"
            col = index(repo)
            for i in range(0, len(rows), 16):
                group = rows[i : i + 16]
                vectors = local_model.infer(
                    repo, uid, "index", texts=[row[4] for row in group]
                )
                col.upsert(
                    ids=[row[0] for row in group],
                    embeddings=vectors,
                    metadatas=[{"doc": uid} for _ in group],
                )
            with repo.engine.begin() as c:
                c.exec_driver_sql("BEGIN IMMEDIATE")
                finish_replacement(c, repo.owner, uid)
                c.exec_driver_sql(
                    "INSERT OR REPLACE INTO passages VALUES(?,?,?,?,?,?)", rows
                )
                c.exec_driver_sql(
                    "UPDATE library SET state='ready' WHERE id=? AND owner_id=?",
                    (uid, repo.owner),
                )
            return
        except Failure as exc:
            msg = exc.message
        except Exception:  # noqa: BLE001 - no file contents in errors
            msg = "处理未完成。" + msg
        with repo.engine.begin() as c:
            c.exec_driver_sql(
                "UPDATE library SET state='failed',error=? WHERE id=? AND owner_id=?",
                (msg, uid, repo.owner),
            )


def restart(repo, owners):
    jobs = []
    with repo.engine.begin() as c:
        for o in owners:
            c.exec_driver_sql(
                "UPDATE assistant_jobs SET state='failed',error='服务重启，原稿已保留。请重新发起。' WHERE owner_id=? AND state='running'",
                (o,),
            )
            c.exec_driver_sql(
                "UPDATE library SET state='queued' WHERE owner_id=? AND state IN ('reading','indexing')",
                (o,),
            )
            c.exec_driver_sql(
                "UPDATE local_runs SET outcome='INTERRUPTED' WHERE owner_id=? AND outcome='running'",
                (o,),
            )
            jobs.extend(
                (o, *r)
                for r in c.exec_driver_sql(
                    "SELECT id,kind FROM library WHERE owner_id=? AND state='queued'",
                    (o,),
                )
            )

    def resume():
        for o, uid, kind in jobs:
            ingest(Repo(Path(repo.engine.url.database), o), uid, kind)

    if jobs:
        threading.Thread(target=resume, daemon=True).start()


def search(repo, text, ids, subject="search", limit=6):
    if not ids:
        return []
    ready = {i.id for i in entries(repo) if i.state == "ready"}
    # Previously approved reports retain the exact document version they cited.
    pinned = set()
    if subject != "search":
        with repo.engine.connect() as c:
            sources = c.exec_driver_sql(
                """SELECT r.source_ids FROM reports r JOIN approvals a ON r.id=a.report_id AND r.owner_id=a.owner_id WHERE r.id=? AND r.owner_id=?""",
                (subject, repo.owner),
            ).scalar()
            if sources:
                pinned = set(json.loads(sources))
    if not set(ids) <= ready | pinned:
        raise Failure("SOURCE", "部分资料已不可用，请重新核对。", 409)
    vector = local_model.infer(repo, subject, "retrieval", texts=[text[:1800]])[0]
    try:
        result = index(repo).query(
            query_embeddings=[vector],
            where={"doc": {"$in": ids}},
            n_results=limit,
            include=["distances"],
        )
    except Exception:  # noqa: BLE001 - vector client boundary
        raise Failure("INDEX", "索引暂不可用，请检查知识库。", 503) from None
    hits = []
    with repo.engine.connect() as c:
        for key, distance in zip(result["ids"][0], result["distances"][0], strict=True):
            row = (
                c.exec_driver_sql(
                    """SELECT p.id,p.doc,l.name,l.kind,p.page,p.passage,p.page_text FROM passages p
              JOIN library l ON l.id=p.doc AND p.owner_id=l.owner_id
              WHERE p.id=? AND p.owner_id=? AND l.state='ready' AND (l.trashed=0 OR l.id IN (SELECT value FROM json_each(?)))""",
                    (key, repo.owner, json.dumps(list(pinned))),
                )
                .mappings()
                .first()
            )
            if row and row["doc"] in ids and distance < 0.68:
                hits.append(Hit(**row))
    return hits


def citations(repo, rid):
    report = repo.get(rid)
    if not report.source_ids:
        return []
    with repo.engine.connect() as c:
        rows = c.exec_driver_sql(
            """SELECT p.id,p.doc,l.name,l.kind,p.page,p.passage,p.page_text,t.n,t.version,t.section
         FROM citations t JOIN passages p ON t.passage_id=p.id AND t.owner_id=p.owner_id
         JOIN library l ON l.id=p.doc AND p.owner_id=l.owner_id
         WHERE t.report_id=? AND t.owner_id=? ORDER BY t.n,t.version,t.section""",
            (rid, repo.owner),
        ).mappings()
        return [Citation(**r) for r in rows if r["doc"] in report.source_ids]


def library_router(repo):
    router = APIRouter(prefix="/api/v1")

    @router.get("/library")
    def listing() -> list[Entry]:
        return entries(repo)

    @router.post("/library", status_code=202)
    async def upload(
        request: Request, tasks: BackgroundTasks, x_filename: str = Header()
    ) -> Entry:
        return await store_file(request, tasks, x_filename)

    @router.get("/library/trash")
    def trash() -> list[Entry]:
        return entries(repo, trash=True)

    def move(uid, data, restore):
        with repo.engine.begin() as c:
            c.exec_driver_sql("BEGIN IMMEDIATE")
            check_change(c, repo.owner, uid, data, restore=restore)
            archive(c, repo.owner, uid, restore)
        return {"ok": True}

    @router.post("/library/{uid}/remove")
    def remove(uid: str, data: Change) -> dict[str, bool]:
        return move(uid, data, False)

    @router.post("/library/{uid}/restore")
    def restore(uid: str, data: Change) -> dict[str, bool]:
        return move(uid, data, True)

    @router.post("/library/{uid}/replace", status_code=202)
    async def replace(
        uid: str,
        request: Request,
        tasks: BackgroundTasks,
        x_filename: str = Header(),
        x_revision: int = Header(ge=1),
        x_confirmed: str = Header(),
    ) -> Entry:
        change = Change(revision=x_revision, confirmed=x_confirmed == "true")
        with repo.engine.connect() as c:
            check_change(c, repo.owner, uid, change)
        return await store_file(request, tasks, x_filename, uid, change)

    async def store_file(request, tasks, x_filename, old=None, change=None):
        name, kind = files.filename(x_filename)
        uid = uuid4().hex
        path = home(repo) / uid
        digest = hashlib.sha256()
        size = 0
        keep = False
        try:
            with path.open("xb") as f:
                path.chmod(0o600)
                async for piece in request.stream():
                    size += len(piece)
                    if size > files.LIMIT:
                        raise Failure("SIZE", "每份资料最多 50 MB。", 413)
                    digest.update(piece)
                    f.write(piece)
            files.check(path, kind)
            with repo.engine.begin() as c:
                c.exec_driver_sql("BEGIN IMMEDIATE")
                actor_revision = (
                    check_change(c, repo.owner, old, change) if old else None
                )
                inserted = bool(
                    c.exec_driver_sql(
                        "INSERT OR IGNORE INTO library(id,owner_id,name,kind,created,size,digest,state) VALUES(?,?,?,?,?,?,?,'queued')",
                        (uid, repo.owner, name, kind, now(), size, digest.hexdigest()),
                    ).rowcount
                )
                existing = c.exec_driver_sql(
                    "SELECT id FROM library WHERE owner_id=? AND digest=?",
                    (repo.owner, digest.hexdigest()),
                ).scalar_one()
                if inserted and old:
                    c.exec_driver_sql(
                        "UPDATE library SET replaces=?,base_revision=?,actor_revision=? WHERE id=?",
                        (old, change.revision, actor_revision, uid),
                    )
                resubmit = False
                if old and not inserted:
                    resubmit = bool(
                        c.exec_driver_sql(
                            """UPDATE library SET state='queued',revision=revision+1,error=NULL,base_revision=?,actor_revision=?
                    WHERE id=? AND owner_id=? AND replaces=? AND state='failed' AND trashed=0 AND kind=? AND name=?""",
                            (
                                change.revision,
                                actor_revision,
                                existing,
                                repo.owner,
                                old,
                                kind,
                                name,
                            ),
                        ).rowcount
                    )
                if (
                    not inserted
                    and not resubmit
                    and (
                        old
                        or c.exec_driver_sql(
                            "SELECT trashed FROM library WHERE id=?", (existing,)
                        ).scalar_one()
                    )
                ):
                    raise Failure(
                        "DUPLICATE", "内容已存在，请在知识库或回收站中核对。", 409
                    )
                item = Entry(
                    **c.exec_driver_sql(
                        "SELECT id,name,kind,created,size,state,pages,error,revision,replaces FROM library WHERE id=?",
                        (existing,),
                    )
                    .mappings()
                    .one()
                )
            keep = inserted
            if keep or resubmit:
                tasks.add_task(
                    ingest,
                    Repo(Path(repo.engine.url.database), repo.owner),
                    existing,
                    kind,
                )
            return item
        finally:
            if not keep:
                path.unlink(missing_ok=True)

    @router.post("/library/{uid}/retry", status_code=202)
    def retry(uid: str, tasks: BackgroundTasks) -> Entry:
        with repo.engine.begin() as c:
            c.exec_driver_sql("BEGIN IMMEDIATE")
            old = c.exec_driver_sql(
                "SELECT replaces,base_revision,actor_revision FROM library WHERE id=? AND owner_id=? AND trashed=0 AND state='failed'",
                (uid, repo.owner),
            ).first()
            if old and old.replaces:
                raise Failure(
                    "CONFIRM", "覆盖未完成，原件保留。请从原件重新确认覆盖。", 409
                )
            if not c.exec_driver_sql(
                "UPDATE library SET state='queued',error=NULL,revision=revision+1 WHERE id=? AND owner_id=? AND state='failed' AND trashed=0",
                (uid, repo.owner),
            ).rowcount:
                raise Failure("STATE", "此文件不可重试。", 409)
        item = next(e for e in entries(repo) if e.id == uid)
        tasks.add_task(
            ingest, Repo(Path(repo.engine.url.database), repo.owner), uid, item.kind
        )
        return item

    @router.post("/library/search")
    def find(data: Search) -> list[Hit]:
        return search(
            repo,
            data.text,
            [item.id for item in entries(repo) if item.state == "ready"],
            limit=12,
        )

    @router.get("/reports/{rid}/sources")
    def selected(rid: str) -> list[str]:
        return repo.get(rid).source_ids

    @router.put("/reports/{rid}/sources")
    def link(rid: str, data: Selection) -> Report:
        report = repo.get(rid)
        if report.mode != "real" or report.outline_locked or report.status == "running":
            raise Failure("STATE", "该报告的参考资料已锁定。", 409)
        ids = sorted(set(data.ids))
        if report.local_outline and not ids:
            raise Failure(
                "LOCAL", "本报告使用本机资料，请至少保留一份。", 409
            )
        if not set(ids) <= {item.id for item in entries(repo) if item.state == "ready"}:
            raise Failure("SOURCE", "资料不可用。", 404)
        with repo.engine.begin() as c:
            c.exec_driver_sql("BEGIN IMMEDIATE")
            if not set(ids) <= {
                item.id for item in entries(repo) if item.state == "ready"
            }:
                raise Failure("SOURCE", "资料不可用。", 404)
            if not c.exec_driver_sql(
                """UPDATE reports SET source_ids=? WHERE id=? AND owner_id=? AND source_ids=?
              AND status!='running' AND (local_outline=0 OR ?!='[]') AND NOT EXISTS(SELECT 1 FROM approvals WHERE report_id=reports.id)""",
                (
                    json.dumps(ids),
                    rid,
                    repo.owner,
                    json.dumps(sorted(data.previous)),
                    json.dumps(ids),
                ),
            ).rowcount:
                raise Failure("CONFLICT", "资料选择已变化，请刷新。", 409)
        return repo.get(rid)

    @router.get("/reports/{rid}/citations")
    def refs(rid: str) -> list[Citation]:
        return citations(repo, rid)

    return router
