from fastapi import APIRouter, Depends
from app.models.schemas import HealthResponse
from app.services.embedding_service import EmbeddingService
from app.core.config import settings

router = APIRouter()


@router.get("/health", response_model=HealthResponse)
async def health_check():
    embedding_service = EmbeddingService()
    embedding_status = "available" if embedding_service.is_available() else "unavailable"
    
    provider_health = {}
    try:
        from app.providers.ollama_provider import OllamaProvider
        ollama = OllamaProvider()
        provider_health["ollama"] = await ollama.check_health()
    except:
        provider_health["ollama"] = False
    
    try:
        from app.providers.gemini_provider import GeminiProvider
        gemini = GeminiProvider()
        provider_health["gemini"] = await gemini.check_health()
    except:
        provider_health["gemini"] = False
    
    return HealthResponse(
        status="healthy",
        embedding_status=embedding_status,
        selected_provider=settings.default_provider,
        provider_health=provider_health
    )

