import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from sqlalchemy import text

from app.bridge_webhook import router as bridge_router
from app.config import get_settings
from app.db.session import SessionLocal, init_db
from app.webhook import router as webhook_router

LOG_FORMAT = "%(asctime)s %(levelname)s %(name)s: %(message)s"


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    settings = get_settings()
    logging.basicConfig(level=settings.log_level, format=LOG_FORMAT)
    init_db()

    worker = None
    if settings.reminders_enabled:
        from app.integrations.whatsapp_provider import get_whatsapp
        from app.services.message_handler import default_calendar, default_visual
        from app.workers.reminder_worker import ReminderWorker

        worker = ReminderWorker(settings, SessionLocal, default_calendar, get_whatsapp,
                                visual=default_visual(settings))
        worker.start()
    yield
    if worker:
        worker.stop()


app = FastAPI(title="Genius Agenda AI", lifespan=lifespan)
app.include_router(webhook_router)
app.include_router(bridge_router)


@app.get("/health")
def health() -> dict[str, str]:
    with SessionLocal() as session:
        session.execute(text("SELECT 1"))
    return {"status": "ok"}
