import pytest
from app.services.github_service import GitHubService


@pytest.mark.asyncio
async def test_parse_github_url():
    service = GitHubService()
    
    # Valid URLs
    assert service.parse_github_url("https://github.com/tiangolo/fastapi") == ("tiangolo", "fastapi")
    assert service.parse_github_url("https://github.com/tiangolo/fastapi.git") == ("tiangolo", "fastapi")
    assert service.parse_github_url("github.com/tiangolo/fastapi") == ("tiangolo", "fastapi")
    
    # Invalid URLs
    assert service.parse_github_url("https://gitlab.com/user/repo") == (None, None)
    assert service.parse_github_url("https://github.com/user") == (None, None)
    assert service.parse_github_url("not-a-url") == (None, None)


@pytest.mark.asyncio
async def test_should_ignore_file():
    from app.services.chunking_service import ChunkingService
    service = ChunkingService()
    
    assert service.should_ignore_file("node_modules/package.json") == True
    assert service.should_ignore_file("dist/index.js") == True
    assert service.should_ignore_file(".git/config") == True
    assert service.should_ignore_file("__pycache__/module.pyc") == True
    assert service.should_ignore_file("src/app.py") == False
    assert service.should_ignore_file("README.md") == False
    assert service.should_ignore_file("package-lock.json") == True


@pytest.mark.asyncio
async def test_get_language():
    from app.services.chunking_service import ChunkingService
    service = ChunkingService()
    
    assert service.get_language("app.py") == "python"
    assert service.get_language("app.js") == "javascript"
    assert service.get_language("app.ts") == "typescript"
    assert service.get_language("app.tsx") == "typescript"
    assert service.get_language("README.md") == "markdown"
    assert service.get_language("config.json") == "json"
    assert service.get_language("image.png") == None

