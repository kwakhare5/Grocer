"""Local landing page; Swiggy sign-in remains disabled until verified."""

from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles

SITE = Path(__file__).resolve().parent / 'site'
HEADERS = {'Cache-Control': 'no-store', 'Referrer-Policy': 'no-referrer'}


def create_website(*, connect_enabled=False):
    site = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    site.mount('/static', StaticFiles(directory=SITE), name='static')

    @site.get('/')
    def home():
        return FileResponse(SITE / 'index.html', headers=HEADERS)

    @site.get('/privacy')
    def privacy():
        return FileResponse(SITE / 'privacy.html', headers=HEADERS)

    @site.get('/terms')
    def terms():
        return FileResponse(SITE / 'terms.html', headers=HEADERS)

    @site.post('/connect')
    def connect():
        if not connect_enabled:
            raise HTTPException(status_code=503, detail='Swiggy sign-in is not available yet.', headers=HEADERS)
        return Response(status_code=204, headers=HEADERS)

    return site


app = create_website()
