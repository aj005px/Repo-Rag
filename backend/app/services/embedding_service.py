import os
import pickle
import hashlib
import numpy as np
from typing import List, Dict, Any, Optional
from app.core.config import settings
from app.core.logging import setup_logging

logger = setup_logging()


class EmbeddingService:
    def __init__(self):
        self.model = None
        self.model_name = settings.embedding_model
        self.cache_dir = os.path.abspath(os.path.join(settings.data_dir, "embeddings_cache"))
        os.makedirs(self.cache_dir, exist_ok=True)
        self.cache = {}
        self._load_cache()
    
    def _load_cache(self):
        cache_file = os.path.join(self.cache_dir, f"{self._safe_model_name()}.pkl")
        if os.path.exists(cache_file):
            try:
                with open(cache_file, 'rb') as f:
                    self.cache = pickle.load(f)
                logger.info(f"Loaded {len(self.cache)} cached embeddings")
            except Exception as e:
                logger.warning(f"Failed to load embedding cache: {e}")
                self.cache = {}
    
    def _save_cache(self):
        cache_file = os.path.join(self.cache_dir, f"{self._safe_model_name()}.pkl")
        try:
            with open(cache_file, 'wb') as f:
                pickle.dump(self.cache, f)
        except Exception as e:
            logger.warning(f"Failed to save embedding cache: {e}")
    
    def _safe_model_name(self):
        return self.model_name.replace('/', '_').replace('-', '_')
    
    def _get_cache_key(self, text: str) -> str:
        return hashlib.sha256(f"{self.model_name}:{text}".encode('utf-8')).hexdigest()
    
    def initialize(self):
        if self.model is None:
            try:
                from sentence_transformers import SentenceTransformer
                logger.info(f"Loading embedding model: {self.model_name}")
                self.model = SentenceTransformer(self.model_name)
                logger.info("Embedding model loaded successfully")
            except Exception as e:
                logger.error(f"Failed to load embedding model: {e}")
                raise
    
    def get_embedding(self, text: str) -> Optional[np.ndarray]:
        self.initialize()
        cache_key = self._get_cache_key(text)
        if cache_key in self.cache:
            return self.cache[cache_key]
        
        try:
            embedding = self.model.encode(text, convert_to_numpy=True)
            self.cache[cache_key] = embedding
            # Save cache periodically
            if len(self.cache) % 100 == 0:
                self._save_cache()
            return embedding
        except Exception as e:
            logger.error(f"Error generating embedding: {e}")
            return None
    
    def get_embeddings_batch(self, texts: List[str]) -> List[Optional[np.ndarray]]:
        self.initialize()
        embeddings = []
        to_compute = []
        to_compute_indices = []
        
        for i, text in enumerate(texts):
            cache_key = self._get_cache_key(text)
            if cache_key in self.cache:
                embeddings.append(self.cache[cache_key])
            else:
                embeddings.append(None)
                to_compute.append(text)
                to_compute_indices.append(i)
        
        if to_compute:
            try:
                batch_embeddings = self.model.encode(to_compute, convert_to_numpy=True, batch_size=settings.embedding_batch_size)
                for idx, emb in zip(to_compute_indices, batch_embeddings):
                    embeddings[idx] = emb
                    cache_key = self._get_cache_key(to_compute[to_compute_indices.index(idx)])
                    self.cache[cache_key] = emb
                self._save_cache()
            except Exception as e:
                logger.error(f"Error generating batch embeddings: {e}")
                for idx in to_compute_indices:
                    embeddings[idx] = None
        
        return embeddings
    
    def is_available(self) -> bool:
        try:
            self.initialize()
            return self.model is not None
        except:
            return False
    
    def save_cache(self):
        self._save_cache()

