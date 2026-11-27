from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from app.api.routes import router
from app.api.archive import router as archive_router
from app.api.growth_events import router as growth_events_router
from app.api.slideshow import router as slideshow_router
from app.core.config import settings
from app.db.sqlite import init_db

app = FastAPI(title=settings.app_name, version='0.1.0')
# Local dev, NAS/LAN and Tailscale hostnames all reach the same lightweight API.
# No credentials/cookies are used; no login or write auth exists yet.
app.add_middleware(CORSMiddleware, allow_origins=['*'], allow_credentials=False, allow_methods=['*'], allow_headers=['*'])
app.include_router(router, prefix=settings.api_prefix)
app.include_router(archive_router, prefix=settings.api_prefix)
app.include_router(growth_events_router, prefix=settings.api_prefix)
app.include_router(slideshow_router, prefix=settings.api_prefix)

@app.on_event('startup')
def startup(): init_db()
