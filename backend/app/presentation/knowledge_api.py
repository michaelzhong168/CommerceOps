from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, Request, Response
from starlette.concurrency import run_in_threadpool

from app.application.knowledge import (
    MAX_DOCUMENT_BYTES,
    KnowledgeStore,
    import_knowledge,
    search_knowledge,
)
from app.domain.knowledge import (
    MAX_QUERY_CHARS,
    MAX_SEARCH_HITS,
    InvalidKnowledge,
    KnowledgeDocument,
    KnowledgeIndex,
    KnowledgeResults,
    KnowledgeSource,
)


def knowledge_router(store: KnowledgeStore) -> APIRouter:
    router = APIRouter(prefix="/api/v1/datasets/{dataset_id}/knowledge", tags=["knowledge"])

    @router.get("/documents")
    def list_documents(dataset_id: str) -> list[KnowledgeDocument]:
        return store.list_documents(dataset_id)

    @router.get("/index")
    def index_status(dataset_id: str) -> KnowledgeIndex:
        return store.index_status(dataset_id)

    @router.post("/documents", status_code=201)
    async def upload_document(
        dataset_id: str,
        request: Request,
        name: Annotated[str, Query(min_length=1, max_length=180, pattern=r"^[^\x00-\x1f\x7f]+$")],
    ) -> KnowledgeDocument:
        media_type = request.headers.get("content-type", "").partition(";")[0].strip().lower()
        if media_type not in ("text/plain", "text/markdown"):
            raise HTTPException(415, "请选择 TXT 或 Markdown 文件。")
        content = bytearray()
        async for chunk in request.stream():
            if len(content) + len(chunk) > MAX_DOCUMENT_BYTES:
                raise HTTPException(413, "资料文件不能超过 512 KiB。")
            content.extend(chunk)
        try:
            return await run_in_threadpool(
                import_knowledge, store, dataset_id, name, bytes(content)
            )
        except InvalidKnowledge as error:
            raise HTTPException(422, str(error)) from error

    @router.get("/documents/{document_id}")
    def source(dataset_id: str, document_id: str) -> KnowledgeSource:
        return store.get_source(dataset_id, document_id)

    @router.delete("/documents/{document_id}", status_code=204)
    def delete(dataset_id: str, document_id: str) -> Response:
        store.delete_document(dataset_id, document_id)
        return Response(status_code=204)

    @router.get("/search")
    def search(
        dataset_id: str,
        q: Annotated[str, Query(min_length=1, max_length=MAX_QUERY_CHARS)],
        limit: Annotated[int, Query(ge=1, le=MAX_SEARCH_HITS)] = 6,
    ) -> KnowledgeResults:
        try:
            return search_knowledge(store, dataset_id, q, limit)
        except InvalidKnowledge as error:
            raise HTTPException(422, str(error)) from error

    return router
