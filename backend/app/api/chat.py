from fastapi import APIRouter, HTTPException
from typing import List
from app.models.schemas import ChatRequest, ChatResponse, SearchResult
from app.services.chat_service import ChatService
from app.services.retrieval_service import RetrievalService
from app.storage.database import db
import aiosqlite

router = APIRouter()
chat_service = ChatService()
retrieval_service = RetrievalService()


@router.post("/repositories/{repo_id}/chat", response_model=ChatResponse)
async def chat_with_repository(repo_id: str, request: ChatRequest):
    # Verify repo exists
    async with aiosqlite.connect(db.db_path) as conn:
        cursor = await conn.execute("SELECT repo_id FROM repositories WHERE repo_id = ?", (repo_id,))
        if not await cursor.fetchone():
            raise HTTPException(status_code=404, detail="Repository not found")
    
    try:
        result = await chat_service.chat(
            repo_id=repo_id,
            question=request.question,
            history=request.history
        )
        return ChatResponse(**result)
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/repositories/{repo_id}/search", response_model=List[SearchResult])
async def search_repository(repo_id: str, query: str):
    # Verify repo exists
    async with aiosqlite.connect(db.db_path) as conn:
        cursor = await conn.execute("SELECT repo_id FROM repositories WHERE repo_id = ?", (repo_id,))
        if not await cursor.fetchone():
            raise HTTPException(status_code=404, detail="Repository not found")
    
    try:
        chunks = await retrieval_service.retrieve(repo_id, query)
        results = []
        for chunk in chunks:
            results.append(SearchResult(
                file_path=chunk.file_path,
                content=chunk.content,
                line_start=chunk.line_start,
                line_end=chunk.line_end,
                score=chunk.score,
                language=chunk.language
            ))
        return results
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

