import uuid
import json
import os
import hashlib
import time
from datetime import datetime
from typing import Dict, Any, List, Optional
from app.core.config import settings
from app.core.logging import setup_logging
from app.services.github_service import GitHubService
from app.services.chunking_service import ChunkingService
from app.storage.database import db

logger = setup_logging()


class IndexingService:
    def __init__(self):
        self.github = GitHubService()
        self.chunker = ChunkingService()
        self.embedding_service = None  # Lazy load
    
    def _get_embedding_service(self):
        if self.embedding_service is None:
            from app.services.embedding_service import EmbeddingService
            self.embedding_service = EmbeddingService()
        return self.embedding_service
    
    def compute_cache_key(self, repo_url: str, commit_sha: str = "", chunking_version: str = "v1") -> str:
        key = f"{repo_url}:{commit_sha}:{chunking_version}:{settings.embedding_model}"
        return hashlib.sha256(key.encode()).hexdigest()
    
    async def check_existing_index(self, cache_key: str) -> Optional[Dict[str, Any]]:
        try:
            async with aiosqlite.connect(db.db_path) as conn:
                conn.row_factory = aiosqlite.Row
                cursor = await conn.execute(
                    "SELECT * FROM repositories WHERE cache_key = ?",
                    (cache_key,)
                )
                row = await cursor.fetchone()
                if row:
                    return dict(row)
        except:
            pass
        return None
    
    async def index_repository(self, repository_url: str, progress_callback=None) -> Dict[str, Any]:
        start_time = time.time()
        owner, repo = self.github.parse_github_url(repository_url)
        if not owner or not repo:
            raise ValueError(f"Invalid GitHub URL: {repository_url}")
        
        # Get repo info
        if progress_callback:
            progress_callback("validating_repository", "Fetching repository info...")
        repo_info = await self.github.get_repo_info(owner, repo)
        if not repo_info:
            raise ValueError(f"Repository not found or inaccessible: {owner}/{repo}")
        
        commit_sha = repo_info.get('default_branch') or repo_info.get('master_branch') or 'main'
        # Try to get actual commit SHA
        try:
            async with httpx.AsyncClient(timeout=settings.github_api_timeout) as client:
                resp = await client.get(
                    f"https://api.github.com/repos/{owner}/{repo}/commits/{repo_info['default_branch']}",
                    headers=self.github.headers
                )
                if resp.status_code == 200:
                    commit_sha = resp.json().get('sha', commit_sha)
        except:
            pass
        
        cache_key = self.compute_cache_key(repository_url, commit_sha)
        
        # Check cache
        # (would check DB - simplified for now)
        
        repo_id = str(uuid.uuid4())
        
        # Get repo tree
        if progress_callback:
            progress_callback("discovering_files", "Discovering files...")
        tree_data = await self.github.get_repo_tree(owner, repo, repo_info.get('default_branch') or 'main', recursive=True)
        if not tree_data:
            raise ValueError("Failed to fetch repository tree")
        
        # Filter relevant files
        files_to_fetch = []
        for item in tree_data.get('tree', []):
            if item.get('type') == 'blob':
                path = item.get('path', '')
                if self.chunker.should_ignore_file(path):
                    continue
                language = self.chunker.get_language(path)
                if language is None:
                    # Skip unknown files
                    continue
                # Check size roughly (GitHub API gives size in bytes)
                size = item.get('size', 0)
                if size > settings.max_file_size_mb * 1024 * 1024:
                    continue
                files_to_fetch.append(path)
        
        if len(files_to_fetch) > settings.max_total_files:
            raise ValueError(f"Too many files ({len(files_to_fetch)}) to index")
        
        # Fetch files
        if progress_callback:
            progress_callback("fetching_files", f"Fetching {len(files_to_fetch)} files...")
        file_contents = await self.github.get_multiple_files(
            owner, repo, files_to_fetch, 
            ref=repo_info.get('default_branch'),
            max_concurrent=settings.max_concurrent_requests
        )
        
        # Chunk files
        if progress_callback:
            progress_callback("chunking", "Chunking files...")
        all_chunks = []
        for path, content in file_contents.items():
            chunks = self.chunker.chunk_file(content, path, repo_id=repo_id, commit_sha=commit_sha)
            all_chunks.extend(chunks)
        
        # Generate embeddings
        if progress_callback:
            progress_callback("embedding", f"Generating embeddings for {len(all_chunks)} chunks...")
        embedding_service = self._get_embedding_service()
        if embedding_service.is_available():
            texts = [c.content for c in all_chunks]
            embeddings = embedding_service.get_embeddings_batch(texts)
        else:
            raise ValueError("Embedding service not available")
        
        duration = time.time() - start_time
        
        # Save to database
        await self._save_index(repo_id, repository_url, owner, repo, repo_info, 
                             file_contents, all_chunks, embeddings, cache_key, duration)
        
        if progress_callback:
            progress_callback("saving_index", "Saving index to disk...")
        
        if progress_callback:
            progress_callback("complete", "Indexing complete!")
        
        return {
            "repo_id": repo_id,
            "status": "complete",
            "cached": False,
            "file_count": len(file_contents),
            "chunk_count": len(all_chunks),
            "duration_seconds": duration
        }
    
    async def _save_index(self, repo_id, url, owner, repo, repo_info, file_contents, 
                         all_chunks, embeddings, cache_key, duration):
        import aiosqlite
        import numpy as np
        
        async with aiosqlite.connect(db.db_path) as conn:
            # Save repository
            await conn.execute("""
                INSERT INTO repositories (repo_id, owner, name, full_name, description,
                    default_branch, commit_sha, file_count, chunk_count, duration_seconds, cache_key)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                repo_id, owner, repo, f"{owner}/{repo}",
                repo_info.get('description'),
                repo_info.get('default_branch'),
                repo_info.get('sha') if False else cache_key[:8],  # simplified
                len(file_contents),
                len(all_chunks),
                duration,
                cache_key
            ))
            
            # Save files
            for path, content in file_contents.items():
                lang = self.chunker.get_language(path)
                chunk_count = sum(1 for c in all_chunks if c.file_path == path)
                import hashlib
                content_hash = hashlib.sha256(content.encode()).hexdigest()
                await conn.execute("""
                    INSERT INTO files (repo_id, path, language, size, content_hash, chunk_count)
                    VALUES (?, ?, ?, ?, ?, ?)
                """, (repo_id, path, lang, len(content), content_hash, chunk_count))
            
            # Save chunks and embeddings
            embedding_service = self._get_embedding_service()
            for chunk, emb in zip(all_chunks, embeddings):
                if emb is None:
                    continue
                # Save chunk
                await conn.execute("""
                    INSERT INTO chunks (id, repo_id, file_path, content, language,
                        chunk_index, line_start, line_end, content_hash)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """, (
                    chunk.id, chunk.repo_id, chunk.file_path, chunk.content,
                    chunk.language, chunk.chunk_index, chunk.line_start, 
                    chunk.line_end, chunk.content_hash
                ))
                # Save embedding
                emb_bytes = emb.tobytes() if hasattr(emb, 'tobytes') else pickle.dumps(emb)
                await conn.execute("""
                    INSERT INTO embeddings (chunk_id, repo_id, embedding, model)
                    VALUES (?, ?, ?, ?)
                """, (chunk.id, repo_id, emb_bytes, embedding_service.model_name))
            
            await conn.commit()


# Import aiosqlite at module level for the methods
import aiosqlite
import httpx
import pickle

