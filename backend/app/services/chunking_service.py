import re
from typing import List, Dict, Any, Optional
from app.core.config import settings
from app.core.logging import setup_logging

logger = setup_logging()


class Chunk:
    def __init__(self, content: str, file_path: str, language: str, chunk_index: int,
                 line_start: int, line_end: int, repo_id: str = None, commit_sha: str = None):
        self.content = content
        self.file_path = file_path
        self.language = language
        self.chunk_index = chunk_index
        self.line_start = line_start
        self.line_end = line_end
        self.repo_id = repo_id
        self.commit_sha = commit_sha
        self.id = f"{repo_id}:{file_path}:{chunk_index}" if repo_id else f"{file_path}:{chunk_index}"
        import hashlib
        self.content_hash = hashlib.sha256(content.encode('utf-8')).hexdigest()


class ChunkingService:
    def __init__(self):
        self.chunk_size = settings.chunk_size_lines
        self.overlap = settings.chunk_overlap_lines
    
    def should_ignore_file(self, path: str) -> bool:
        """Check if file should be ignored"""
        ignore_dirs = {'.git', 'node_modules', 'dist', 'build', '.venv', 'venv', 
                      'vendor', 'coverage', '__pycache__', '.pytest_cache', 
                      '.next', 'out', 'target', 'bin', 'obj'}
        ignore_extensions = {'.png', '.jpg', '.jpeg', '.gif', '.svg', '.ico', 
                           '.pdf', '.zip', '.tar', '.gz', '.exe', '.dll', '.so',
                           '.dylib', '.pyc', '.pyo', '.class', '.jar', '.war',
                           '.lock', '.min.js', '.min.css', '.map'}
        ignore_files = {'package-lock.json', 'yarn.lock', 'Pipfile.lock', 
                       'poetry.lock', 'Cargo.lock', 'go.sum'}
        
        parts = path.split('/')
        for part in parts:
            if part in ignore_dirs:
                return True
            # Be more specific about dotfiles
            if part == '.git' or part.startswith('.venv') or part == '.pytest_cache':
                return True
        
        filename = path.split('/')[-1]
        if filename in ignore_files:
            return True
        
        for ext in ignore_extensions:
            if path.endswith(ext):
                return True
        
        # Check for minified
        if '.min.' in filename:
            return True
        
        if filename.endswith('-lock.json'):
            return True
        
        return False
    
    def get_language(self, path: str) -> Optional[str]:
        ext_map = {
            '.py': 'python',
            '.js': 'javascript',
            '.ts': 'typescript',
            '.jsx': 'javascript',
            '.tsx': 'typescript',
            '.java': 'java',
            '.go': 'go',
            '.rs': 'rust',
            '.c': 'c',
            '.cpp': 'cpp',
            '.cc': 'cpp',
            '.h': 'c',
            '.hpp': 'cpp',
            '.html': 'html',
            '.css': 'css',
            '.scss': 'scss',
            '.json': 'json',
            '.yaml': 'yaml',
            '.yml': 'yaml',
            '.toml': 'toml',
            '.md': 'markdown',
            '.sql': 'sql',
            '.sh': 'bash',
            '.bash': 'bash',
            '.txt': 'text',
        }
        for ext, lang in ext_map.items():
            if path.endswith(ext):
                return lang
        return None
    
    def is_binary(self, content: str) -> bool:
        # Check for null bytes
        if '\x00' in content:
            return True
        # Check ratio of non-printable chars
        non_printable = sum(1 for c in content if ord(c) < 32 and c not in '\n\r\t')
        if len(content) > 0 and non_printable / len(content) > 0.3:
            return True
        return False
    
    def chunk_file(self, content: str, file_path: str, repo_id: str = None, commit_sha: str = None) -> List[Chunk]:
        if not content or self.is_binary(content):
            return []
        
        language = self.get_language(file_path)
        lines = content.split('\n')
        
        chunks = []
        # Try source-aware chunking for supported languages
        if language in ['python', 'javascript', 'typescript']:
            chunks = self._chunk_by_functions(lines, content, file_path, language, repo_id, commit_sha)
            if chunks:
                return chunks
        
        # Fallback to line-based chunking
        return self._chunk_by_lines(lines, file_path, language, repo_id, commit_sha)
    
    def _chunk_by_lines(self, lines: List[str], file_path: str, language: str, 
                        repo_id: str = None, commit_sha: str = None) -> List[Chunk]:
        chunks = []
        i = 0
        chunk_idx = 0
        
        while i < len(lines):
            # Determine chunk end
            end = min(i + self.chunk_size, len(lines))
            # Try to end at a blank line or reasonable boundary
            if end < len(lines):
                # Look ahead a bit for a good break point
                for j in range(end, min(end + 20, len(lines))):
                    if lines[j].strip() == '':
                        end = j
                        break
            
            chunk_lines = lines[i:end]
            chunk_content = '\n'.join(chunk_lines)
            if chunk_content.strip():  # Skip empty chunks
                chunks.append(Chunk(
                    content=chunk_content,
                    file_path=file_path,
                    language=language,
                    chunk_index=chunk_idx,
                    line_start=i + 1,
                    line_end=end,
                    repo_id=repo_id,
                    commit_sha=commit_sha
                ))
                chunk_idx += 1
            
            # Move forward with overlap
            i = end - self.overlap if end - self.overlap > i else end
        
        return chunks
    
    def _chunk_by_functions(self, lines: List[str], content: str, file_path: str, 
                           language: str, repo_id: str = None, commit_sha: str = None) -> List[Chunk]:
        chunks = []
        # Simple regex-based function/class detection
        if language == 'python':
            # Match def and class at start of line (possibly with spaces)
            pattern = r'^(class\s+\w+|def\s+\w+)'
        elif language in ['javascript', 'typescript']:
            pattern = r'^(class\s+\w+|function\s+\w+|const\s+\w+\s*=.*=>|export\s+(default\s+)?(class|function))'
        else:
            return []
        
        # Find boundaries
        boundaries = []
        for i, line in enumerate(lines):
            if re.match(pattern, line.strip()):
                boundaries.append(i)
        
        if not boundaries:
            return []
        
        chunk_idx = 0
        for idx, start in enumerate(boundaries):
            end = boundaries[idx + 1] if idx + 1 < len(boundaries) else len(lines)
            # Limit chunk size
            if end - start > self.chunk_size * 2:
                end = min(start + self.chunk_size * 2, len(lines))
            
            chunk_lines = lines[start:end]
            chunk_content = '\n'.join(chunk_lines)
            if chunk_content.strip():
                chunks.append(Chunk(
                    content=chunk_content,
                    file_path=file_path,
                    language=language,
                    chunk_index=chunk_idx,
                    line_start=start + 1,
                    line_end=end,
                    repo_id=repo_id,
                    commit_sha=commit_sha
                ))
                chunk_idx += 1
        
        return chunks

