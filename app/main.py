from contextlib import asynccontextmanager
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from app.routes.auth import router as auth_router
from app.routes.dashboards import router as dashboards_router
from app.routes.questions import router as questions_router
from app.routes.exams import router as exams_router
from app.routes.proctoring import router as proctoring_router
from app.routes.grading import router as grading_router
from app.routes.reattempts import router as reattempts_router
from app.routes.admin import router as admin_router
from app.services.scheduler_service import start_scheduler, stop_scheduler, restore_scheduled_sessions
from app.database.session import ensure_compatible_schema


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Startup: Ensure backward-compatible schema columns, start APScheduler, restore sessions
    ensure_compatible_schema()
    start_scheduler()
    restore_scheduled_sessions()
    yield
    # Shutdown: Stop APScheduler gracefully
    stop_scheduler()


app = FastAPI(
    title="AI-Based Intelligent Examination Platform with Automated Proctoring",
    description="Intelligent Examination Platform Backend: Auth, RBAC, Question Bank, Exam Config, Timed Session Engine, Answer APIs, Auto-Evaluation",
    version="1.0.0",
    lifespan=lifespan,
)

# Configure CORS explicitly for localhost / 127.0.0.1 origins (POST, OPTIONS, auth & content headers)
ALLOWED_ORIGINS = [
    "http://localhost:3000",
    "http://127.0.0.1:3000",
]

app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_origin_regex=r"^https?://(localhost|127\.0\.0\.1)(:\d+)?$",
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["Content-Disposition"],
)


@app.exception_handler(Exception)
async def global_exception_handler(request: Request, exc: Exception):
    """Return structured JSON with CORS headers on unexpected errors so browsers don't mask them as Failed to fetch."""
    origin = request.headers.get("origin")
    headers = {}
    if origin:
        headers["Access-Control-Allow-Origin"] = origin
        headers["Access-Control-Allow-Credentials"] = "true"
    return JSONResponse(
        status_code=500,
        content={"detail": f"Internal server error: {str(exc)}"},
        headers=headers,
    )

# Include Routers
app.include_router(auth_router)
app.include_router(dashboards_router)
app.include_router(questions_router)
app.include_router(exams_router)
app.include_router(proctoring_router)
app.include_router(grading_router)
app.include_router(reattempts_router)
app.include_router(admin_router)


@app.get("/", tags=["Health"])
def root():
    return {
        "status": "online",
        "service": "AI-Based Intelligent Examination Platform",
        "version": "1.0.0"
    }


@app.get("/health", tags=["Health"])
def health():
    return {"status": "healthy"}

