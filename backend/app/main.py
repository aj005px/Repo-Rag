from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
import os
from app.api import health, repositories, chat, providers
from app.storage.database import db
from app.core.config import settings
from app.core.logging import setup_logging

logger = setup_logging()

app = FastAPI(
    title="RepoRAG API",
    description="GitHub Repository RAG Assistant API",
    version="1.0.0",
    docs_url="/docs",
    redoc_url="/redoc"
)

# CORS
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS", "PATCH"],
    allow_headers=["*"],
)

# Include routers
app.include_router(health.router, prefix="/api", tags=["health"])
app.include_router(health.router, tags=["health"])  # Also at root level
app.include_router(repositories.router, prefix="/api", tags=["repositories"])
app.include_router(chat.router, prefix="/api", tags=["chat"])
app.include_router(providers.router, prefix="/api", tags=["providers"])


@app.on_event("startup")
async def startup_event():
    logger.info("Starting RepoRAG API...")
    # Initialize database
    await db.init_db()
    logger.info("Database initialized")
    
    # Ensure data directory exists
    data_dir = os.path.abspath(settings.data_dir)
    os.makedirs(data_dir, exist_ok=True)
    os.makedirs(os.path.join(data_dir, "embeddings_cache"), exist_ok=True)
    
    logger.info(f"Data directory: {data_dir}")


@app.get("/")
async def root():
    return {
        "message": "RepoRAG API",
        "version": "1.0.0",
        "docs": "/docs"
    }

