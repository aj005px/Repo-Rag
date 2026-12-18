from typing import List, AsyncGenerator, Optional
from app.providers.base import BaseLLMProvider
from app.core.config import settings
from app.core.logging import setup_logging

logger = setup_logging()


class GeminiProvider(BaseLLMProvider):
    def __init__(self, model: str = None, api_key: str = None):
        super().__init__(model or settings.gemini_default_model)
        self.api_key = api_key or settings.gemini_api_key
        self.client = None
        if self.api_key:
            try:
                from google import genai
                self.client = genai.Client(api_key=self.api_key)
            except Exception as e:
                logger.error(f"Failed to initialize Gemini client: {e}")
    
    async def generate(self, prompt: str, context: str = "", **kwargs) -> str:
        if not self.client:
            raise ValueError("Gemini API key not configured")
        
        system_prompt = """You are a helpful coding assistant that answers questions about GitHub repositories.
You must ONLY use the provided code context to answer. If the context doesn't contain enough information
to answer the question, say so clearly and suggest what files or information might help.
Always cite specific files and line ranges when relevant.
Do not make up information about the codebase."""
        
        full_prompt = f"{system_prompt}\n\n{context}\n\nQuestion: {prompt}\n\nAnswer:"
        
        try:
            response = self.client.models.generate_content(
                model=self.model,
                contents=full_prompt,
                config={
                    "temperature": kwargs.get("temperature", 0.1),
                    "top_p": kwargs.get("top_p", 0.9),
                    "max_output_tokens": kwargs.get("max_output_tokens", 2048),
                }
            )
            return response.text
        except Exception as e:
            logger.error(f"Gemini generation error: {e}")
            raise
    
    async def generate_stream(self, prompt: str, context: str = "", **kwargs) -> AsyncGenerator[str, None]:
        if not self.client:
            raise ValueError("Gemini API key not configured")
        
        system_prompt = """You are a helpful coding assistant that answers questions about GitHub repositories.
You must ONLY use the provided code context to answer. If the context doesn't contain enough information
to answer the question, say so clearly and suggest what files or information might help.
Always cite specific files and line ranges when relevant.
Do not make up information about the codebase."""
        
        full_prompt = f"{system_prompt}\n\n{context}\n\nQuestion: {prompt}\n\nAnswer:"
        
        try:
            response = self.client.models.generate_content_stream(
                model=self.model,
                contents=full_prompt,
                config={
                    "temperature": kwargs.get("temperature", 0.1),
                    "top_p": kwargs.get("top_p", 0.9),
                    "max_output_tokens": kwargs.get("max_output_tokens", 2048),
                }
            )
            for chunk in response:
                if chunk.text:
                    yield chunk.text
        except Exception as e:
            logger.error(f"Gemini streaming error: {e}")
            raise
    
    async def check_health(self) -> bool:
        if not self.client:
            return False
        try:
            # Try a simple API call
            await self.list_models()
            return True
        except:
            return False
    
    async def list_models(self) -> List[str]:
        if not self.client:
            return []
        try:
            # Return common Gemini models
            return [
                "gemini-1.5-flash",
                "gemini-1.5-pro",
                "gemini-1.0-pro",
                "gemini-2.0-flash-exp",
            ]
        except Exception as e:
            logger.error(f"Error listing Gemini models: {e}")
            return []
    
    def get_provider_name(self) -> str:
        return "gemini"
    
    def set_api_key(self, api_key: str):
        self.api_key = api_key
        try:
            from google import genai
            self.client = genai.Client(api_key=api_key)
        except Exception as e:
            logger.error(f"Failed to update Gemini client: {e}")
            self.client = None
