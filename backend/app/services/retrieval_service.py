import numpy as np
from typing import List, Dict, Any, Tuple
from app.core.config import settings
from app.core.logging import setup_logging

logger = setup_logging()


class RetrievedChunk:
    def __init__(self, content: str, file_path: str, line_start: int, line_end: int, 
                 score: float = 0.0, language: str = None):
        self.content = content
        self.file_path = file_path
        self.line_start = line_start
        self.line_end = line_end
        self.score = score
        self.language = language


class RetrievalService:
    def __init__(self):
        self.embedding_service = None
    
    def _get_embedding_service(self):
        if self.embedding_service is None:
            from app.services.embedding_service import EmbeddingService
            self.embedding_service = EmbeddingService()
        return self.embedding_service
    
    def cosine_similarity(self, a: np.ndarray, b: np.ndarray) -> float:
        if a is None or b is None:
            return 0.0
        try:
            a_norm = np.linalg.norm(a)
            b_norm = np.linalg.norm(b)
            if a_norm == 0 or b_norm == 0:
                return 0.0
            return float(np.dot(a, b) / (a_norm * b_norm))
        except:
            return 0.0
    
    def simple_keyword_match(self, query: str, text: str) -> float:
        query_terms = set(query.lower().split())
        text_terms = set(text.lower().split())
        if not query_terms:
            return 0.0
        matches = len(query_terms.intersection(text_terms))
        return matches / len(query_terms)
    
    async def retrieve(self, repo_id: str, query: str, top_k: int = None) -> List[RetrievedChunk]:
        import aiosqlite
        import pickle
        from app.storage.database import db
        from app.core.config import settings
        
        top_k = top_k or settings.default_top_k
        embedding_service = self._get_embedding_service()
        query_emb = embedding_service.get_embedding(query)
        
        results = []
        
        async with aiosqlite.connect(db.db_path) as conn:
            conn.row_factory = aiosqlite.Row
            cursor = await conn.execute("""
                SELECT c.id, c.file_path, c.content, c.line_start, c.line_end, 
                       c.language, e.embedding, e.model
                FROM chunks c
                LEFT JOIN embeddings e ON c.id = e.chunk_id
                WHERE c.repo_id = ?
            """, (repo_id,))
            rows = await cursor.fetchall()
            
            for row in rows:
                chunk = RetrievedChunk(
                    content=row['content'],
                    file_path=row['file_path'],
                    line_start=row['line_start'],
                    line_end=row['line_end'],
                    language=row['language']
                )
                # Compute score
                score = 0.0
                if query_emb is not None and row['embedding']:
                    try:
                        emb = pickle.loads(row['embedding'])
                        score += self.cosine_similarity(query_emb, emb) * 0.7
                    except:
                        pass
                # Keyword matching
                score += self.simple_keyword_match(query, row['content']) * 0.3
                chunk.score = score
                results.append(chunk)
        
        # Sort by score and return top_k
        results.sort(key=lambda x: x.score, reverse=True)
        return results[:top_k]

