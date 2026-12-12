"""`POST /api/knowledge/search`: scoped semantic search (Phase 6, RET-01, RET-02).

Open to all four roles: the verified token's role and clinic scope the result set, they do not
gate the route. The response is cited text and scores, never a vector. Failure bodies are
fixed strings that never echo the query: 403 `clinic not in scope`, 422 `query_too_long`,
503 `search unavailable` with `Retry-After`. Only outcome states are logged, never the query.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse

from libs.auth.current_user import AuthenticatedUser, get_current_user
from services.knowledge.config import settings
from services.knowledge.scope import Principal, ScopeDenied
from services.knowledge.search.models import SearchRequest, SearchResponse
from services.knowledge.search.service import (
    QueryTooLong,
    SearchService,
    SearchUnavailable,
    build_search_service,
)

router = APIRouter(prefix="/api/knowledge", tags=["knowledge"])

_RETRY_AFTER = {"Retry-After": "5"}
_UNAVAILABLE_BODY = {"detail": "search unavailable"}


async def get_search_service(request: Request) -> SearchService:
    """The process's search service, composed once on the first request and reused.

    `async` on purpose: the session factory is bound to the RUNNING event loop, which a sync
    dependency (run in a worker thread) does not have; it also makes the build atomic, since
    nothing awaits between the check and the store.
    """
    service = getattr(request.app.state, "search_service", None)
    if service is None:
        service = build_search_service(settings)
        request.app.state.search_service = service
    return service


def _unavailable() -> JSONResponse:
    return JSONResponse(status_code=503, content=_UNAVAILABLE_BODY, headers=_RETRY_AFTER)


@router.post("/search", response_model=SearchResponse)
async def search(
    body: SearchRequest,
    user: AuthenticatedUser = Depends(get_current_user),
    service: SearchService = Depends(get_search_service),
) -> SearchResponse | JSONResponse:
    try:
        return await service.search(Principal(role=user.role, clinic_id=user.clinic_id), body)
    except ScopeDenied:
        return JSONResponse(status_code=403, content={"detail": "clinic not in scope"})
    except QueryTooLong:
        return JSONResponse(
            status_code=422,
            content={
                "detail": [
                    {
                        "loc": ["body", "query"],
                        "msg": "query exceeds the embedding model window",
                        "type": "query_too_long",
                    }
                ]
            },
        )
    except SearchUnavailable:
        return _unavailable()
