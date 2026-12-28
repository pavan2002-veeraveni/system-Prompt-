import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.routes import router
from app.config import settings

logging.basicConfig(
    level=getattr(logging, settings.log_level.upper(), logging.INFO),
    format="%(asctime)s %(levelname)s %(name)s %(message)s",
)
logger = logging.getLogger("workbench.main")


@asynccontextmanager
async def lifespan(_app: FastAPI):
    if settings.auto_init_db:
        from sqlalchemy import text
        from sqlalchemy.exc import IntegrityError

        from app.db.models import Base
        from app.db.session import DATABASE_URL, engine
        from app.eval.seed_data import seed

        logger.info("AUTO_INIT_DB=true: ensuring schema and default seed data exist.")
        if DATABASE_URL.startswith("postgresql"):
            with engine.begin() as conn:
                conn.execute(text("SELECT pg_advisory_xact_lock(505001)"))
                Base.metadata.create_all(conn)
        else:
            Base.metadata.create_all(engine)
        try:
            seed()
        except IntegrityError:
            logger.info("Default seed already initialized by another worker.")
    yield


app = FastAPI(title="System Prompt Workbench API", version="1.0.0", lifespan=lifespan)

allowed_origins = [origin.strip() for origin in settings.cors_origins.split(",") if origin.strip()]
app.add_middleware(
    CORSMiddleware,
    allow_origins=allowed_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(router)
