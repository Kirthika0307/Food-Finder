"""HTTP entrypoint. Health works before ingest. Recommendations need a catalog."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi import FastAPI, Form, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, JSONResponse
from starlette.templating import Jinja2Templates

from app.config import Settings, cors_origins, load_settings
from app.limit import RATE_LIMIT_MESSAGE, RateLimiter, client_ip, is_local_client
from app.recommend import RecommendationResponse, recommend, response_json
from generation.client import ChatClient, HttpChatClient
from catalog.paths import INGEST_COMMAND
from catalog.store import Catalog, CatalogError, resolve_startup_catalog
from retrieval.retrieve import PREFERENCE_MAX_LENGTH, RetrievalError

_AUTO = object()
_TEMPLATES = Jinja2Templates(directory=Path(__file__).resolve().parent / "templates")
_BUDGETS = (
    ("low", "Low (under ₹400)"),
    ("medium", "Medium (₹400–₹800)"),
    ("high", "High (above ₹800)"),
)
_CATALOG_MISSING = f"Catalog is not loaded. Run `{INGEST_COMMAND}`."


def create_app(
    settings: Settings | None = None,
    catalog: Any = _AUTO,
    chat_client: Any = _AUTO,
    rate_limit: int | None = None,
) -> FastAPI:
    app = FastAPI(title="Food Finder")
    app.state.settings = settings if settings is not None else load_settings()
    app.add_middleware(
        CORSMiddleware,
        allow_origins=cors_origins(),
        allow_methods=["GET", "POST"],
        allow_headers=["*"],
    )
    app.state.catalog = _bind_catalog(
        resolve_startup_catalog() if catalog is _AUTO else catalog
    )
    app.state.chat_client = _bind_client(app.state.settings, chat_client)
    app.state.rate_limiter = RateLimiter() if rate_limit is None else RateLimiter(limit=rate_limit)

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/meta/locations")
    def meta_locations() -> dict[str, list[str]]:
        loaded = _require_catalog(app)
        return {"locations": _sorted_names(loaded.meta.locations)}

    @app.get("/meta/cuisines")
    def meta_cuisines() -> dict[str, list[str]]:
        loaded = _require_catalog(app)
        return {"cuisines": _sorted_names(loaded.meta.cuisines)}

    @app.get("/", response_class=HTMLResponse)
    def home(request: Request) -> HTMLResponse:
        status_code = 200 if app.state.catalog is not None else 503
        return _page(request, values=_blank_form(), status_code=status_code)

    @app.post("/", response_class=HTMLResponse)
    def submit_form(
        request: Request,
        location: str = Form(""),
        budget: str = Form(""),
        cuisine: str = Form(""),
        min_rating: str = Form(""),
        preferences: str = Form(""),
    ) -> HTMLResponse:
        values = {
            "location": location,
            "budget": budget,
            "cuisine": cuisine,
            "min_rating": min_rating,
            "preferences": preferences,
        }
        if app.state.catalog is None:
            return _page(request, values=values, status_code=503)
        limited = _reject_if_limited(request)
        if limited is not None:
            return _page(
                request,
                values=values,
                error=RATE_LIMIT_MESSAGE,
                status_code=429,
            )
        try:
            result = recommend(
                app.state.catalog,
                _form_payload(values),
                settings=app.state.settings,
                chat_client=app.state.chat_client,
            )
        except RetrievalError as exc:
            return _page(request, values=values, error=str(exc), status_code=400)
        return _page(request, values=values, result=result)

    @app.post("/recommendations")
    def recommendations(request: Request, payload: dict[str, Any]) -> Any:
        loaded = _require_catalog(app)
        limited = _reject_if_limited(request)
        if limited is not None:
            return limited
        try:
            result = recommend(
                loaded,
                payload,
                settings=app.state.settings,
                chat_client=app.state.chat_client,
            )
        except RetrievalError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return response_json(result)

    return app


def _bind_client(settings: Settings, chat_client: Any) -> ChatClient | None:
    if chat_client is not _AUTO:
        return chat_client
    if not settings.llm_enabled:
        return None
    return HttpChatClient(settings)


def _bind_catalog(catalog: Catalog | None) -> Catalog | None:
    if catalog is None:
        return None
    if not catalog.meta.locations or not catalog.meta.cuisines:
        raise CatalogError(
            "catalog_meta.json has no locations or cuisines. "
            f"Run `{INGEST_COMMAND}`."
        )
    return catalog


def _require_catalog(app: FastAPI) -> Catalog:
    catalog = app.state.catalog
    if catalog is None:
        raise HTTPException(status_code=503, detail=_CATALOG_MISSING)
    return catalog


def _form_payload(values: dict[str, str]) -> dict[str, str]:
    payload = {
        "location": values["location"],
        "budget": values["budget"],
        "cuisine": values["cuisine"],
        "preferences": values["preferences"],
    }
    if values["min_rating"].strip():
        payload["min_rating"] = values["min_rating"]
    return payload


def _blank_form() -> dict[str, str]:
    return {
        "location": "",
        "budget": "medium",
        "cuisine": "",
        "min_rating": "3.5",
        "preferences": "",
    }


def _page(
    request: Request,
    *,
    values: dict[str, str],
    result: RecommendationResponse | None = None,
    error: str | None = None,
    status_code: int = 200,
) -> HTMLResponse:
    catalog = request.app.state.catalog
    return _TEMPLATES.TemplateResponse(
        request,
        "index.html",
        {
            "locations": _sorted_names(catalog.meta.locations) if catalog else [],
            "cuisines": _sorted_names(catalog.meta.cuisines) if catalog else [],
            "budgets": _BUDGETS,
            "values": values,
            "result": result,
            "error": error,
            "catalog_error": None if catalog else _CATALOG_MISSING,
            "preference_limit": PREFERENCE_MAX_LENGTH,
        },
        status_code=status_code,
    )


def _reject_if_limited(request: Request) -> JSONResponse | None:
    """Limit recommendation calls from outside localhost. Local use stays open."""
    host = client_ip(
        request.client.host if request.client is not None else "",
        request.headers.get("x-forwarded-for"),
        request.headers.get("x-real-ip"),
    )
    if is_local_client(host):
        return None
    limiter: RateLimiter = request.app.state.rate_limiter
    if limiter.allow(host):
        return None
    return JSONResponse(
        status_code=429,
        content={"detail": RATE_LIMIT_MESSAGE},
    )


def _sorted_names(names: tuple[str, ...]) -> list[str]:
    return sorted(names, key=str.casefold)


app = create_app()
