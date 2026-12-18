import aiosqlite
import json
import os
from typing import Optional, List, Dict, Any
from app.core.config import settings
from app.core.logging import setup_logging

logger = setup_logging()


class Database:
    def __init__(self, db_path: str = None):
        if db_path is None:
            data_dir = os.path.abspath(settings.data_dir)
            os.makedirs(data_dir, exist_ok=True)
            db_path = os.path.join(data_dir, "reporag.db")
        self.db_path = db_path
    
    async def init_db(self):
        async with aiosqlite.connect(self.db_path) as db:
            await db.execute("""
                CREATE TABLE IF NOT EXISTS repositories (
                    repo_id TEXT PRIMARY KEY,
                    owner TEXT NOT NULL,
                    name TEXT NOT NULL,
                    full_name TEXT NOT NULL,
                    description TEXT,
                    default_branch TEXT,
                    commit_sha TEXT,
                    indexed_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    file_count INTEGER,
                    chunk_count INTEGER,
                    duration_seconds REAL,
                    languages TEXT,
                    cache_key TEXT
                )
            """)
            
            await db.execute("""
                CREATE TABLE IF NOT EXISTS chunks (
                    id TEXT PRIMARY KEY,
                    repo_id TEXT NOT NULL,
                    file_path TEXT NOT NULL,
                    content TEXT NOT NULL,
                    language TEXT,
                    chunk_index INTEGER,
                    line_start INTEGER,
                    line_end INTEGER,
                    content_hash TEXT,
                    FOREIGN KEY (repo_id) REFERENCES repositories (repo_id)
                )
            """)
            
            await db.execute("""
                CREATE TABLE IF NOT EXISTS embeddings (
                    chunk_id TEXT PRIMARY KEY,
                    repo_id TEXT NOT NULL,
                    embedding BLOB NOT NULL,
                    model TEXT NOT NULL,
                    FOREIGN KEY (chunk_id) REFERENCES chunks (id)
                )
            """)
            
            await db.execute("""
                CREATE TABLE IF NOT EXISTS files (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    repo_id TEXT NOT NULL,
                    path TEXT NOT NULL,
                    language TEXT,
                    size INTEGER,
                    content_hash TEXT,
                    chunk_count INTEGER,
                    FOREIGN KEY (repo_id) REFERENCES repositories (repo_id)
                )
            """)
            
            await db.execute("CREATE INDEX IF NOT EXISTS idx_chunks_repo ON chunks(repo_id)")
            await db.execute("CREATE INDEX IF NOT EXISTS idx_files_repo ON files(repo_id)")
            await db.commit()
            logger.info(f"Database initialized at {self.db_path}")


db = Database()
