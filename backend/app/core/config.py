from pydantic_settings import BaseSettings
from pydantic import Field
from typing import List, Optional
import os


class Settings(BaseSettings):
    # Server
    host: str = Field(default="127.0.0.1")
    port: int = Field(default=8000)
    debug: bool = Field(default=False)
    
    # CORS
    cors_origins: List[str] = Field(default=["http://localhost:5173", "http://127.0.0.1:5173"])
    
    # Data
    data_dir: str = Field(default="../data")
    
    # GitHub
    github_token: Optional[str] = Field(default=None)
    github_api_timeout: int = Field(default=30)
    
    # Provider
    default_provider: str = Field(default="ollama")  # ollama or gemini
    
    # Ollama
    ollama_base_url: str = Field(default="http://localhost:11434")
    ollama_default_model: str = Field(default="llama3.1:8b")
    
    # Gemini
    gemini_api_key: Optional[str] = Field(default=None)
    gemini_default_model: str = Field(default="gemini-1.5-flash")
    
    # Embeddings
    embedding_model: str = Field(default="sentence-transformers/all-MiniLM-L6-v2")
    embedding_batch_size: int = Field(default=32)
    
    # Indexing limits
    max_file_size_mb: int = Field(default=1)
    max_total_files: int = Field(default=10000)
    max_repo_size_mb: int = Field(default=500)
    max_concurrent_requests: int = Field(default=10)
    
    # Retrieval
    default_top_k: int = Field(default=10)
    max_context_tokens: int = Field(default=8000)
    
    # Chunking
    chunk_size_lines: int = Field(default=80)
    chunk_overlap_lines: int = Field(default=10)
    use_tree_sitter: bool = Field(default=True)
    
    class Config:
        env_file = ".env"
        env_file_encoding = "utf-8"
        case_sensitive = False


settings = Settings()
