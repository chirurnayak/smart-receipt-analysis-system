import os
from pathlib import Path

from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parents[1] / ".env")

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from .database import upgrade_schema
from .routes import auth, categories, exports, ocr, receipts, transactions, users


upgrade_schema()

app = FastAPI(title="Smart Receipt Analysis System API", version="1.0.0")

default_origins = "http://127.0.0.1:5173,http://localhost:5173,http://localhost:3000"
origins = [item.strip() for item in os.getenv("CORS_ORIGINS", default_origins).split(",") if item.strip()]
app.add_middleware(
    CORSMiddleware,
    allow_origins=origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth.router, prefix="/api/v1")
app.include_router(users.router, prefix="/api/v1")
app.include_router(receipts.router, prefix="/api/v1")
app.include_router(categories.router, prefix="/api/v1")
app.include_router(transactions.router, prefix="/api/v1")
app.include_router(ocr.router, prefix="/api/v1")
app.include_router(exports.router, prefix="/api/v1")


@app.get("/health")
def health():
    return {"status": "ok"}


def _resolve_frontend_dist() -> Path | None:
    app_root = Path(__file__).resolve().parents[1]
    repo_root = Path(__file__).resolve().parents[2]
    for candidate in (app_root / "dist", repo_root / "web-app" / "dist"):
        if candidate.is_dir() and (candidate / "index.html").is_file():
            return candidate.resolve()
    return None


frontend_dist = _resolve_frontend_dist()
if frontend_dist is not None:
    assets_dir = frontend_dist / "assets"
    if assets_dir.is_dir():
        app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="frontend-assets")

    index_file = frontend_dist / "index.html"

    @app.get("/{full_path:path}", include_in_schema=False)
    def serve_spa(full_path: str):
        if full_path == "api" or full_path.startswith("api/"):
            raise HTTPException(status_code=404, detail="Not Found")

        if full_path:
            candidate = (frontend_dist / full_path).resolve()
            if candidate.is_relative_to(frontend_dist) and candidate.is_file():
                return FileResponse(candidate)

        return FileResponse(index_file, headers={"Cache-Control": "no-cache"})
