"""One isolated corpus per process, one token per access boundary."""

import os
import threading
from contextlib import asynccontextmanager
from dataclasses import asdict
from hmac import compare_digest
from pathlib import Path
from typing import Annotated
from uuid import uuid4

from fastapi import Depends, FastAPI, HTTPException, Response
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, ConfigDict, Field

from . import Index


class Search(BaseModel):
    model_config = ConfigDict(extra="forbid")
    query: str = Field(min_length=1, max_length=512)
    direct: bool = False
    exhaustive: bool = False
    offset: int = Field(default=0, ge=0)
    limit: int = Field(default=20, ge=1, le=100)
    snapshot: str | None = None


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


def create_app():
    # Keep index construction and all access serialized. A rebuild never exposes a half index.
    lock = threading.Lock()
    token = os.environ.get("MAILSEARCH_TOKEN", "")
    if len(token) < 32 or not token.isascii() or not token.isprintable() or " " in token:
        raise RuntimeError("Укажите MAILSEARCH_TOKEN из 32 или более символов ASCII без пробелов")
    folder = Path(os.environ["MAILSEARCH_ROOT"]).resolve(strict=True)
    if not folder.is_dir():
        raise RuntimeError("MAILSEARCH_ROOT должен указывать на папку")

    def refresh():
        warnings = app.state.index.rebuild(folder)
        app.state.snapshot = uuid4().hex
        app.state.warnings = len(warnings)
        return {"snapshot": app.state.snapshot, "warnings": len(warnings)}

    @asynccontextmanager
    async def lifespan(app):
        app.state.index = configured_index()
        try:
            refresh()
            yield
        finally:
            app.state.index.close()

    app = FastAPI(
        title="Context Mail Search",
        lifespan=lifespan,
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )

    def verify(
        credentials: Annotated[
            HTTPAuthorizationCredentials | None, Depends(HTTPBearer(auto_error=False))
        ],
    ):
        if not credentials or not compare_digest(credentials.credentials.encode(), token.encode()):
            raise HTTPException(401, "Требуется ключ", headers={"WWW-Authenticate": "Bearer"})

    @app.get("/health")
    def health():
        return {"status": "ok"}

    @app.post("/v1/reindex", dependencies=[Depends(verify)])
    def reindex():
        with lock:
            return refresh()

    @app.post("/v1/search", dependencies=[Depends(verify)])
    def search(request: Search, response: Response):
        response.headers["Cache-Control"] = "no-store"
        with lock:
            if request.snapshot and request.snapshot != app.state.snapshot:
                raise HTTPException(409, "Индекс изменился. Начните с первой страницы.")
            try:
                hits = app.state.index.search(
                    request.query, exact=request.direct, exhaustive=request.exhaustive
                )
            except ValueError:
                raise HTTPException(422, "Проверьте запрос и настройки поиска") from None
            end = request.offset + request.limit
            return {
                "snapshot": app.state.snapshot,
                "warnings": app.state.warnings,
                "total": len(hits),
                "next_offset": end if end < len(hits) else None,
                "hits": [asdict(h) for h in hits[request.offset : end]],
            }

    return app
