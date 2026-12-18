import httpx
import json
from typing import List, AsyncGenerator
from app.providers.base import BaseLLMProvider
from app.core.config import settings
from app.core.logging import setup_logging

logger = setup_logging()


class OllamaProvider(BaseLLMProvider):
    def __init__(self, model: str = None):
        super().__init__(model or settings.ollama_default_model)
        self.base_url = settings.ollama_base_url
        
    async def generate(self, prompt: str, context: str = "", **kwargs) -> str:
        system_prompt = """You are a helpful coding assistant that answers questions about GitHub repositories.
You must ONLY use the provided code context to answer. If the context doesn't contain enough information
to answer the question, say so clearly and suggest what files or information might help.
Always cite specific files and line ranges when relevant.
Do not make up information about the codebase."""
        
        full_prompt = f"{system_prompt}\n\n{context}\n\nQuestion: {prompt}\n\nAnswer:"
        
        try:
            async with httpx.AsyncClient(timeout=120.0) as client:
                response = await client.post(
                    f"{self.base_url}/api/generate",
                    json={
                        "model": self.model,
                        "prompt": full_prompt,
                        "stream": False,
                        "options": {
                            "temperature": kwargs.get("temperature", 0.1),
                            "top_p": kwargs.get("top_p", 0.9),
                        }
                    }
                )
                response.raise_for_status()
                data = response.json()
                return data.get("response", "")
        except Exception as e:
            logger.error(f"Ollama generation error: {e}")
            raise
    
    async def generate_stream(self, prompt: str, context: str = "", **kwargs) -> AsyncGenerator[str, None]:
        system_prompt = """You are a helpful coding assistant that answers questions about GitHub repositories.
You must ONLY use the provided code context to answer. If the context doesn't contain enough information
to answer the question, say so clearly and suggest what files or information might help.
Always cite specific files and line ranges when relevant.
Do not make up information about the codebase."""
        
        full_prompt = f"{system_prompt}\n\n{context}\n\nQuestion: {prompt}\n\nAnswer:"
        
        try:
            async with httpx.AsyncClient(timeout=120.0) as client:
                async with client.stream(
                    "POST",
                    f"{self.base_url}/api/generate",
                    json={
                        "model": self.model,
                        "prompt": full_prompt,
                        "stream": True,
                        "options": {
                            "temperature": kwargs.get("temperature", 0.1),
                            "top_p": kwargs.get("top_p", 0.9),
                        }
                    }
                ) as response:
                    response.raise_for_status()
                    async for line in response.aiter_lines():
                        if line.strip():
                            try:
                                data = json.loads(line)
                                if "response" in data:
                                    yield data["response"]
                                if data.get("done", False):
                                    break
                            except json.JSONDecodeError:
                                continue
        except Exception as e:
            logger.error(f"Ollama streaming error: {e}")
            raise
    
    async def check_health(self) -> bool:
        try:
            async with httpx.AsyncClient(timeout=5.0) as client:
                response = await client.get(f"{self.base_url}/api/tags")
                return response.status_code == 200
        except:
            return False
    
    async def list_models(self) -> List[str]:
        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                response = await client.get(f"{self.base_url}/api/tags")
                response.raise_for_status()
                data = response.json()
                models = []
                for model in data.get("models", []):
                    models.append(model.get("name", ""))
                return [m for m in models if m]
        except Exception as e:
            logger.error(f"Error listing Ollama models: {e}")
            return []
    
    def get_provider_name(self) -> str:
        return "ollama"
