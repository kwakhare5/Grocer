"""Landing, privacy, terms, and Swiggy connect routes."""

from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles

SITE = Path(__file__).resolve().parent / 'site'
CSP = (
    "default-src 'self'; "
    "script-src 'self'; "
    "style-src 'self' https://fonts.googleapis.com; "
    "font-src 'self' https://fonts.gstatic.com; "
    "img-src 'self' data:; "
    "connect-src 'self'; "
    "frame-ancestors 'none'; "
    "base-uri 'self'; "
    "form-action 'self'"
)
SECURITY_HEADERS = {
    'Content-Security-Policy': CSP,
    'X-Content-Type-Options': 'nosniff',
    'X-Frame-Options': 'DENY',
    'Referrer-Policy': 'no-referrer',
    'Permissions-Policy': 'camera=(), microphone=(), geolocation=()',
    'Strict-Transport-Security': 'max-age=31536000; includeSubDomains',
}
HEADERS = {'Cache-Control': 'no-store', 'Referrer-Policy': 'no-referrer'}


def create_website(*, connect_enabled=False):
    site = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)

    @site.middleware('http')
    async def add_security_headers(request, call_next):
        response = await call_next(request)
        for key, value in SECURITY_HEADERS.items():
            response.headers.setdefault(key, value)
        return response

    site.mount('/static', StaticFiles(directory=SITE), name='static')

    @site.get('/health')
    def health():
        return Response(
            content='{"ok": true}',
            media_type='application/json',
            headers=HEADERS,
        )

    @site.get('/favicon.ico')
    def favicon():
        return FileResponse(SITE / 'favicon.ico')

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
