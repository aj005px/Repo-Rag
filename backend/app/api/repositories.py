from fastapi import APIRouter, HTTPException, BackgroundTasks
from typing import List
import uuid
from app.models.schemas import IndexRequest, IndexResponse, RepositoryInfo, FileInfo
from app.services.indexing_service import IndexingService
from app.services.github_service import GitHubService
from app.storage.database import db
import aiosqlite

router = APIRouter()
indexing_service = IndexingService()
github_service = GitHubService()

# Store indexing progress
indexing_progress = {}


@router.post("/repositories/index", response_model=IndexResponse)
async def index_repository(request: IndexRequest, background_tasks: BackgroundTasks):
    owner, repo = github_service.parse_github_url(request.repository_url)
    if not owner or not repo:
        raise HTTPException(status_code=400, detail="Invalid GitHub URL")
    
    repo_id = str(uuid.uuid4())
    
    def progress_callback(stage, message):
        indexing_progress[repo_id] = {
            "stage": stage,
            "message": message
        }
    
    try:
        # Run indexing
        result = await indexing_service.index_repository(
            request.repository_url, 
            progress_callback=progress_callback
        )
        result["repo_id"] = result.get("repo_id", repo_id)
        return IndexResponse(**result)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Indexing failed: {str(e)}")


@router.get("/repositories", response_model=List[RepositoryInfo])
async def list_repositories():
    async with aiosqlite.connect(db.db_path) as conn:
        conn.row_factory = aiosqlite.Row
        cursor = await conn.execute("SELECT * FROM repositories ORDER BY indexed_at DESC")
        rows = await cursor.fetchall()
        repos = []
        for row in rows:
            repos.append(RepositoryInfo(
                repo_id=row['repo_id'],
                owner=row['owner'],
                name=row['name'],
                full_name=row['full_name'],
                description=row['description'],
                default_branch=row['default_branch'],
                commit_sha=row['commit_sha'] or '',
                indexed_at=row['indexed_at'],
                file_count=row['file_count'],
                chunk_count=row['chunk_count'],
                duration_seconds=row['duration_seconds'] or 0.0,
                languages=None
            ))
        return repos


@router.get("/repositories/{repo_id}")
async def get_repository(repo_id: str):
    async with aiosqlite.connect(db.db_path) as conn:
        conn.row_factory = aiosqlite.Row
        cursor = await conn.execute("SELECT * FROM repositories WHERE repo_id = ?", (repo_id,))
        row = await cursor.fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Repository not found")
        return dict(row)


@router.get("/repositories/{repo_id}/files", response_model=List[FileInfo])
async def get_repository_files(repo_id: str):
    async with aiosqlite.connect(db.db_path) as conn:
        conn.row_factory = aiosqlite.Row
        cursor = await conn.execute("SELECT * FROM files WHERE repo_id = ?", (repo_id,))
        rows = await cursor.fetchall()
        files = []
        for row in rows:
            files.append(FileInfo(
                path=row['path'],
                language=row['language'],
                size=row['size'],
                chunk_count=row['chunk_count']
            ))
        return files


@router.delete("/repositories/{repo_id}")
async def delete_repository(repo_id: str):
    async with aiosqlite.connect(db.db_path) as conn:
        await conn.execute("DELETE FROM embeddings WHERE repo_id = ?", (repo_id,))
        await conn.execute("DELETE FROM chunks WHERE repo_id = ?", (repo_id,))
        await conn.execute("DELETE FROM files WHERE repo_id = ?", (repo_id,))
        await conn.execute("DELETE FROM repositories WHERE repo_id = ?", (repo_id,))
        await conn.commit()
    return {"status": "deleted", "repo_id": repo_id}

