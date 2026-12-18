import time
from typing import List, Dict, Any, Optional
from app.core.config import settings
from app.core.logging import setup_logging
from app.services.retrieval_service import RetrievalService
from app.providers.ollama_provider import OllamaProvider
from app.providers.gemini_provider import GeminiProvider
from app.models.schemas import Citation

logger = setup_logging()


class ChatService:
    def __init__(self):
        self.retrieval = RetrievalService()
        self.current_provider = None
        self.current_model = None
    
    def get_provider(self, provider_name: str = None, model: str = None):
        provider_name = provider_name or settings.default_provider
        if provider_name == "ollama":
            self.current_provider = OllamaProvider(model=model)
        elif provider_name == "gemini":
            self.current_provider = GeminiProvider(model=model)
        else:
            raise ValueError(f"Unknown provider: {provider_name}")
        self.current_model = model or (settings.ollama_default_model if provider_name == "ollama" else settings.gemini_default_model)
        return self.current_provider
    
    def build_context(self, chunks: List[Any]) -> str:
        context_parts = []
        for i, chunk in enumerate(chunks):
            context_parts.append(f"### File: {chunk.file_path} (lines {chunk.line_start}-{chunk.line_end})")
            context_parts.append(f"\n{chunk.content}\n\n")
        return "\n".join(context_parts)
    
    def build_citations(self, chunks: List[Any], owner: str = None, repo: str = None, branch: str = "main") -> List[Citation]:
        citations = []
        for chunk in chunks[:10]:  # Limit citations
            github_url = f"https://github.com/{owner}/{repo}/blob/{branch}/{chunk.file_path}#L{chunk.line_start}-L{chunk.line_end}" if owner and repo else f"#{chunk.file_path}"
            citations.append(Citation(
                file_path=chunk.file_path,
                line_start=chunk.line_start,
                line_end=chunk.line_end,
                github_url=github_url,
                snippet=chunk.content[:200] + "..." if len(chunk.content) > 200 else chunk.content
            ))
        return citations
    
    async def chat(self, repo_id: str, question: str, provider_name: str = None, 
                   model: str = None, history: List[Dict[str, str]] = None) -> Dict[str, Any]:
        start_time = time.time()
        
        # Retrieve relevant chunks
        retrieved = await self.retrieval.retrieve(repo_id, question)
        
        if not retrieved:
            return {
                "answer": "I don't have enough context from the indexed repository to answer this question. The repository might not have relevant files, or they haven't been indexed properly.",
                "citations": [],
                "retrieval_count": 0,
                "duration_seconds": time.time() - start_time,
                "model_used": model or "none"
            }
        
        # Get repo info for citations
        import aiosqlite
        from app.storage.database import db
        owner = repo = branch = None
        async with aiosqlite.connect(db.db_path) as conn:
            conn.row_factory = aiosqlite.Row
            cursor = await conn.execute(
                "SELECT owner, name, default_branch FROM repositories WHERE repo_id = ?",
                (repo_id,)
            )
            row = await cursor.fetchone()
            if row:
                owner = row['owner']
                repo = row['name']
                branch = row['default_branch'] or "main"
        
        # Build context
        context = self.build_context(retrieved)
        
        # Add history if provided
        history_text = ""
        if history:
            for h in history[-3:]:  # Last 3 turns
                history_text += f"\nPrevious Q: {h.get('question', '')}\nPrevious A: {h.get('answer', '')[:200]}...\n"
        
        full_prompt = question
        if history_text:
            full_prompt = f"{history_text}\n\nCurrent Question: {question}"
        
        # Get provider and generate
        try:
            provider = self.get_provider(provider_name, model)
            if not await provider.check_health():
                raise ValueError(f"{provider.get_provider_name()} is not available. Please check configuration.")
            
            answer = await provider.generate(full_prompt, context=context)
        except Exception as e:
            logger.error(f"Error generating answer: {e}")
            return {
                "answer": f"Error generating answer: {str(e)}. Please check your provider configuration in Settings.",
                "citations": [],
                "retrieval_count": len(retrieved),
                "duration_seconds": time.time() - start_time,
                "model_used": f"{provider_name or settings.default_provider}"
            }
        
        # Build citations
        citations = self.build_citations(retrieved, owner, repo, branch)
        
        return {
            "answer": answer,
            "citations": citations,
            "retrieval_count": len(retrieved),
            "duration_seconds": time.time() - start_time,
            "model_used": self.current_model
        }

