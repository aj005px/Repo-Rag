from fastapi import APIRouter, HTTPException, Body
from typing import List, Optional
from pydantic import BaseModel
from app.models.schemas import ProviderInfo
from app.core.config import settings
from app.providers.ollama_provider import OllamaProvider
from app.providers.gemini_provider import GeminiProvider

router = APIRouter()


class TestProviderRequest(BaseModel):
    provider: str
    model: Optional[str] = None
    api_key: Optional[str] = None


@router.get("/providers", response_model=List[ProviderInfo])
async def get_providers():
    providers = []
    
    # Ollama
    ollama = OllamaProvider()
    ollama_models = await ollama.list_models()
    providers.append(ProviderInfo(
        name="ollama",
        available=await ollama.check_health(),
        models=ollama_models,
        default_model=settings.ollama_default_model
    ))
    
    # Gemini
    gemini = GeminiProvider()
    providers.append(ProviderInfo(
        name="gemini",
        available=await gemini.check_health() if settings.gemini_api_key else False,
        models=["gemini-1.5-flash", "gemini-1.5-pro", "gemini-1.0-pro"],
        default_model=settings.gemini_default_model
    ))
    
    return providers


@router.post("/providers/test")
async def test_provider(request: TestProviderRequest):
    try:
        if request.provider == "ollama":
            provider = OllamaProvider(model=request.model)
            health = await provider.check_health()
            if not health:
                raise HTTPException(status_code=503, detail="Ollama not available")
            models = await provider.list_models()
            return {"status": "ok", "provider": "ollama", "models": models}
        elif request.provider == "gemini":
            provider = GeminiProvider(model=request.model, api_key=request.api_key or settings.gemini_api_key)
            if not provider.api_key:
                raise HTTPException(status_code=400, detail="API key required")
            health = await provider.check_health()
            if not health:
                raise HTTPException(status_code=401, detail="Invalid API key or Gemini unavailable")
            return {"status": "ok", "provider": "gemini"}
        else:
            raise HTTPException(status_code=400, detail="Unknown provider")
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

