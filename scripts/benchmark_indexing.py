#!/usr/bin/env python3
"""
Benchmark script for RepoRAG indexing performance
"""

import asyncio
import time
from app.services.indexing_service import IndexingService
from app.services.github_service import GitHubService


async def benchmark(url: str, name: str):
    print(f"\n=== Benchmarking {name}: {url} ===")
    service = IndexingService()
    
    times = []
    
    def callback(stage, msg):
        print(f"[{stage}] {msg}")
    
    start = time.time()
    try:
        result = await service.index_repository(url, callback)
        total = result['duration_seconds']
        print(f"\n✓ Completed in {total:.2f}s")
        print(f"  Files: {result['file_count']}")
        print(f"  Chunks: {result['chunk_count']}")
        print(f"  Cached: {result['cached']}")
    except Exception as e:
        print(f"✗ Failed: {e}")
        return


async def main():
    # Small test repos
    benchmarks = [
        ("https://github.com/tiangolo/fastapi", "FastAPI"),
    ]
    
    for url, name in benchmarks:
        await benchmark(url, name)


if __name__ == "__main__":
    asyncio.run(main())
```
