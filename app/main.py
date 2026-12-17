from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

app = FastAPI()


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


web = Path(__file__).resolve().parent.parent / "web"
app.mount("/assets", StaticFiles(directory=web), name="assets")


@app.get("/", response_class=FileResponse)
def website() -> Path:
    return web / "index.html"
