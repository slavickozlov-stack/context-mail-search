"""A separate search index for each authorized corpus."""

import json
import os
import threading
from contextlib import asynccontextmanager
from dataclasses import asdict, dataclass, field
from datetime import date
from hmac import compare_digest
from pathlib import Path
from typing import Annotated, Literal
from uuid import uuid4

from fastapi import Depends, FastAPI, HTTPException, Response
from fastapi.responses import FileResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field

from . import Index
from .catalog import Catalog

WEB = Path(__file__).with_name("web")


class Search(BaseModel):
    model_config = ConfigDict(extra="forbid")
    query: str = Field(min_length=1, max_length=512)
    direct: bool = False
    exhaustive: bool = False
    offset: int = Field(default=0, ge=0)
    limit: int = Field(default=20, ge=1, le=100)
    snapshot: str | None = None
    kind: Literal["all", "mail", "attachment", "document"] = "all"
    order: Literal["relevance", "newest", "oldest"] = "relevance"
    since: date | None = None
    until: date | None = None
    sender: str = Field(default="", max_length=256)
    details: bool = False


class Preview(BaseModel):
    source: str
    snapshot: str


def configured_index():
    root = Path(os.getenv("MAILSEARCH_MODELS", ".models"))
    encoder = reranker = None
    name = os.getenv("MAILSEARCH_ENCODER")
    if name:
        from .neural import Encoder

        encoder = Encoder(root, name)
    if os.getenv("MAILSEARCH_RERANK") == "1":
        from .neural import Reranker

        reranker = Reranker(root / "rank-int8")
    return Index(
        encoder=encoder,
        reranker=reranker,
        ann=os.getenv("MAILSEARCH_ANN") == "1",
        minimum=float(os.environ["MAILSEARCH_MINIMUM"])
        if "MAILSEARCH_MINIMUM" in os.environ
        else None,
        shared=True,
    )


@dataclass(frozen=True)
class Permission:
    folder: Path
    editor: bool


def permissions():
    root = Path(os.environ["MAILSEARCH_ROOT"]).resolve(strict=True)
    if not root.is_dir():
        raise RuntimeError("MAILSEARCH_ROOT должен указывать на папку")
    config = os.getenv("MAILSEARCH_ACCESS_FILE")
    grants = {}
    if config:
        rules = json.loads(Path(config).read_text(encoding="utf-8"))
        if not isinstance(rules, list) or not rules:
            raise RuntimeError("Задайте список разрешений")
    else:
        rules = [{"folder": "", "role": "editor", "token_env": "MAILSEARCH_TOKEN"}]
    for rule in rules:
        token = os.getenv(rule["token_env"], "")
        if len(token) < 32 or not token.isascii() or not token.isprintable() or " " in token:
            raise RuntimeError("Требуется ключ из 32 или более символов ASCII без пробелов")
        key = token.encode()
        if key in grants or rule["role"] not in {"reader", "editor"}:
            raise RuntimeError("Повторный ключ или неверная роль")
        name = rule["folder"]
        folder = root / name
        if config and (
            not name
            or name.startswith(".")
            or Path(name).name != name
            or folder.is_symlink()
            or not folder.is_dir()
            or folder.parent != root
            or folder.resolve() != folder
        ):
            raise RuntimeError("Разрешены только отдельные подкаталоги корневой папки")
        grants[key] = Permission(folder, rule["role"] == "editor")
    return grants


@dataclass
class Corpus:
    index: Index
    folder: Path
    snapshot: str = ""
    warnings: int = 0
    catalog: Catalog = field(default_factory=Catalog, init=False)

    def refresh(self):
        if self.folder.is_symlink() or self.folder.resolve() != self.folder:
            raise RuntimeError("Папка источника изменилась")
        catalog = Catalog()
        warnings = self.index.rebuild(self.folder, catalog=catalog)
        self.catalog = catalog
        self.snapshot = uuid4().hex
        self.warnings = len(warnings)
        return {"snapshot": self.snapshot, "warnings": self.warnings}


def create_app():
    return _server(permissions())


def _server(grants, *, demo=False):
    # Keep one copy of model weights. All access to the shared encoder is serialized.
    lock = threading.Lock()
    collections = {}

    @asynccontextmanager
    async def lifespan(app):
        base = None
        try:
            for grant in grants.values():
                if grant.folder in collections:
                    continue
                if base is None:
                    index = base = Index(shared=True) if demo else configured_index()
                else:
                    index = Index(
                        encoder=base.encoder,
                        reranker=base.reranker,
                        ann=base.ann,
                        minimum=base.minimum,
                        shared=True,
                    )
                corpus = Corpus(index, grant.folder)
                collections[grant.folder] = corpus
                corpus.refresh()
            yield
        finally:
            for corpus in collections.values():
                corpus.index.close()
            collections.clear()

    app = FastAPI(
        title="Context Mail Search",
        lifespan=lifespan,
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )

    app.mount("/assets", StaticFiles(directory=WEB), name="assets")

    @app.get("/")
    def home():
        return FileResponse(WEB / "index.html", headers={
            "Content-Security-Policy": "default-src 'self'; object-src 'none'; "
                                       "frame-ancestors 'none'; base-uri 'none'; form-action 'none'",
            "Referrer-Policy": "no-referrer",
            "Cache-Control": "no-store",
        })

    @app.get("/ui-mode")
    def ui_mode():
        return {"demo": demo}

    def verify(
        credentials: Annotated[
            HTTPAuthorizationCredentials | None, Depends(HTTPBearer(auto_error=False))
        ],
    ):
        if demo:
            return grants[None]
        if credentials:
            supplied = credentials.credentials.encode()
            for token, grant in grants.items():
                if compare_digest(supplied, token):
                    return grant
        raise HTTPException(401, "Требуется ключ", headers={"WWW-Authenticate": "Bearer"})

    Access = Annotated[Permission, Depends(verify)]

    @app.get("/health")
    def health():
        return {"status": "ok"}

    @app.post("/v1/reindex")
    def reindex(grant: Access):
        if not grant.editor:
            raise HTTPException(403, "Нужна роль editor")
        with lock:
            return collections[grant.folder].refresh()

    @app.get("/v1/info")
    def info(response: Response, grant: Access):
        response.headers["Cache-Control"] = "no-store"
        with lock:
            corpus = collections[grant.folder]
            return {
                "can_reindex": grant.editor,
                "sources": len(corpus.catalog.items),
                "warnings": corpus.warnings,
                "snapshot": corpus.snapshot,
                "encoder": getattr(corpus.index.encoder, "name", None),
            }

    @app.post("/v1/preview")
    def preview(request: Preview, response: Response, grant: Access):
        response.headers["Cache-Control"] = "no-store"
        with lock:
            corpus = collections[grant.folder]
            if request.snapshot != corpus.snapshot:
                raise HTTPException(409, "Индекс изменился. Повторите поиск.")
            catalog = corpus.catalog
            name = request.source
            if name not in catalog.items:
                raise HTTPException(404, "Источник не найден")
            return {
                **catalog.items[name], "source": name, "text": catalog.text[name],
                "truncated": name in catalog.truncated,
                "attachments": [s for s, m in catalog.items.items() if m["parent"] == name],
            }

    @app.post("/v1/search")
    def search(request: Search, response: Response, grant: Access):
        response.headers["Cache-Control"] = "no-store"
        with lock:
            corpus = collections[grant.folder]
            if request.snapshot and request.snapshot != corpus.snapshot:
                raise HTTPException(409, "Индекс изменился. Начните с первой страницы.")
            try:
                hits = corpus.index.search(
                    request.query, exact=request.direct, exhaustive=request.exhaustive
                )
            except ValueError:
                raise HTTPException(422, "Проверьте запрос и настройки поиска") from None
            hits, counts = corpus.catalog.filter(hits, request)
            end = request.offset + request.limit
            page = hits[request.offset : end]
            result = {
                "snapshot": corpus.snapshot,
                "warnings": corpus.warnings,
                "total": len(hits),
                "next_offset": end if end < len(hits) else None,
                "hits": [asdict(h) for h in page],
            }
            if request.details:
                result["counts"] = counts
                for entry in result["hits"]:
                    entry.update(corpus.catalog.items[entry["source"]])
            return result

    return app
