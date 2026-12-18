import httpx
import re
from typing import Dict, Any, List, Optional, Tuple
from urllib.parse import urlparse
from app.core.config import settings
from app.core.logging import setup_logging

logger = setup_logging()


class GitHubService:
    def __init__(self):
        self.base_url = "https://api.github.com"
        self.headers = {
            "Accept": "application/vnd.github.v3+json",
            "User-Agent": "RepoRAG/1.0"
        }
        if settings.github_token:
            self.headers["Authorization"] = f"token {settings.github_token}"
    
    def parse_github_url(self, url: str) -> Tuple[Optional[str], Optional[str]]:
        """Parse GitHub URL and return (owner, repo)"""
        try:
            # Handle various GitHub URL formats
            url = url.strip()
            # Remove .git suffix
            if url.endswith('.git'):
                url = url[:-4]
            
            # Handle URLs without scheme
            if not url.startswith('http://') and not url.startswith('https://'):
                if url.startswith('github.com/'):
                    url = 'https://' + url
                else:
                    return None, None
            
            parsed = urlparse(url)
            if parsed.netloc not in ['github.com', 'www.github.com']:
                return None, None
            
            path_parts = [p for p in parsed.path.split('/') if p]
            if len(path_parts) >= 2:
                owner = path_parts[0]
                repo = path_parts[1]
                # Basic validation
                if re.match(r'^[a-zA-Z0-9]([a-zA-Z0-9-]*[a-zA-Z0-9])?$', owner) and \
                   re.match(r'^[a-zA-Z0-9._-]+$', repo):
                    return owner, repo
            return None, None
        except Exception as e:
            logger.error(f"Error parsing GitHub URL: {e}")
            return None, None
    
    async def get_repo_info(self, owner: str, repo: str) -> Optional[Dict[str, Any]]:
        # Try with auth first if token exists
        try:
            async with httpx.AsyncClient(timeout=settings.github_api_timeout, follow_redirects=True) as client:
                response = await client.get(
                    f"{self.base_url}/repos/{owner}/{repo}",
                    headers=self.headers
                )
                if response.status_code == 200:
                    return response.json()
                # Try without auth
                headers_no_auth = {k:v for k,v in self.headers.items() if k != 'Authorization'}
                response2 = await client.get(
                    f"{self.base_url}/repos/{owner}/{repo}",
                    headers=headers_no_auth
                )
                if response2.status_code == 200:
                    return response2.json()
                logger.warning(f"GitHub API error {response.status_code}/{response2.status_code} for {owner}/{repo}")
                return None
        except Exception as e:
            logger.error(f"Error fetching repo info: {e}")
            return None
    
    async def get_repo_tree(self, owner: str, repo: str, tree_sha: str, recursive: bool = True) -> Optional[Dict[str, Any]]:
        try:
            async with httpx.AsyncClient(timeout=settings.github_api_timeout) as client:
                url = f"{self.base_url}/repos/{owner}/{repo}/git/trees/{tree_sha}"
                if recursive:
                    url += "?recursive=1"
                response = await client.get(url, headers=self.headers)
                if response.status_code == 200:
                    return response.json()
                elif response.status_code == 403:
                    logger.warning(f"Rate limited fetching tree for {owner}/{repo}")
                return None
        except Exception as e:
            logger.error(f"Error fetching repo tree: {e}")
            return None
    
    async def get_file_content(self, owner: str, repo: str, path: str, ref: str = None) -> Optional[str]:
        try:
            async with httpx.AsyncClient(timeout=settings.github_api_timeout) as client:
                url = f"{self.base_url}/repos/{owner}/{repo}/contents/{path}"
                if ref:
                    url += f"?ref={ref}"
                response = await client.get(url, headers=self.headers)
                if response.status_code == 200:
                    data = response.json()
                    if data.get('encoding') == 'base64' and data.get('content'):
                        import base64
                        content = base64.b64decode(data['content']).decode('utf-8', errors='ignore')
                        return content
                elif response.status_code == 403:
                    logger.warning(f"Rate limited fetching {path} from {owner}/{repo}")
                return None
        except Exception as e:
            logger.error(f"Error fetching file {path}: {e}")
            return None
    
    async def get_multiple_files(self, owner: str, repo: str, paths: List[str], ref: str = None, max_concurrent: int = 10) -> Dict[str, str]:
        import asyncio
        results = {}
        
        semaphore = asyncio.Semaphore(max_concurrent)
        
        async def fetch_one(path):
            async with semaphore:
                content = await self.get_file_content(owner, repo, path, ref)
                if content is not None:
                    results[path] = content
        
        await asyncio.gather(*[fetch_one(p) for p in paths], return_exceptions=True)
        return results

