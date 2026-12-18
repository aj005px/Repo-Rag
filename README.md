# RepoRAG

A fast GitHub repository assistant that uses RAG (Retrieval Augmented Generation) to answer questions about source code.

This repository contains two independent applications:

- **Phase 1** (`backend/` + `frontend/`) — the original FastAPI + React RAG
  assistant. It uses GitHub and LLM providers such as Ollama or Gemini.
- **Phase 2** (`phase2/`) — an offline, rule-based assistant with a small
  verified knowledge base, an inference engine, proof explanations, and an
  optional **dynamic repository import** feature. Phase 2 never calls an AI
  service. It can import a public GitHub repository with the Git CLI, or a
  local folder / ZIP, then index it into local SQLite. GitHub import needs
  internet **once**; after indexing, all questions are answered offline.

Phase 2 is described in [`phase2/README.md`](phase2/README.md). The rest of this
root README documents Phase 1.

## What RepoRAG does

- **Index public GitHub repos**: Paste a GitHub URL and click Index Repository
- **Ask questions about code**: Chat with an AI that answers based on actual repository source code
- **Get grounded answers**: Citations with file paths, line ranges, and links to GitHub
- **Works locally**: Use Ollama for local LLMs or Gemini API - your choice
- **Persistent indexes**: Previously indexed repos don't need reindexing
- **Fast ingestion**: Optimized for quick indexing of small to medium repositories

## Architecture

```
repo-rag/
├── backend/          # FastAPI backend
│   ├── app/
│   │   ├── api/      # API endpoints
│   │   ├── core/     # Config, logging
│   │   ├── models/   # Pydantic schemas
│   │   ├── services/ # Business logic (ingestion, chunking, RAG, etc.)
│   │   ├── providers/# LLM provider implementations
│   │   └── storage/  # Database and persistence
│   └── requirements.txt
└── frontend/         # React + TypeScript + Vite frontend
    └── src/
        ├── components/
        ├── pages/
        ├── services/
        └── styles/
```

## Prerequisites

- Python 3.11+
- Node.js 18+ and npm
- (Optional) [Ollama](https://ollama.ai/) for local LLMs
- (Optional) Google Gemini API key

## Setup Instructions (Linux)

### 1. Backend Setup

```bash
cd backend
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

### 2. Frontend Setup

```bash
cd frontend
npm install
```

### 3. Environment Configuration

```bash
cd backend
cp .env.example .env
```

Edit `.env` to configure your providers:
- For Ollama (local, no API key needed): Set `DEFAULT_PROVIDER=ollama` and ensure Ollama is running
- For Gemini: Set `DEFAULT_PROVIDER=gemini` and add `GEMINI_API_KEY=your_key_here`

### 4. Ollama Setup (Optional but recommended for local use)

```bash
# Install Ollama from https://ollama.ai/
# Pull a model
ollama pull llama3.1:8b  # or any model you prefer
# Check installed models
ollama list
```

### 5. Start the Services

**Terminal 1 - Backend:**
```bash
cd backend
source .venv/bin/activate
uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

**Terminal 2 - Frontend:**
```bash
cd frontend
npm run dev
```

Open [http://localhost:5173](http://localhost:5173) in your browser.

## Example Usage

**Example repository:** https://github.com/tiangolo/fastapi

**Example questions:**
- "Where is the application initialized?"
- "Explain the project architecture"
- "Where does the app start?"
- "How is authentication implemented?"
- "Find the main API endpoints"

## API Endpoints

- `GET /api/health` - Health check
- `POST /api/repositories/index` - Index a GitHub repository
- `GET /api/repositories` - List indexed repositories
- `GET /api/repositories/{repo_id}` - Get repository details
- `GET /api/repositories/{repo_id}/files` - List indexed files
- `POST /api/repositories/{repo_id}/chat` - Chat with the repository
- `POST /api/repositories/{repo_id}/search` - Search chunks
- `GET /api/providers` - List available providers and models
- `POST /api/providers/test` - Test provider connection
- `DELETE /api/repositories/{repo_id}` - Delete repository index

API docs available at [http://localhost:8000/docs](http://localhost:8000/docs)

## How it works

### Indexing
1. **Validate** - Checks GitHub URL and extracts owner/repo
2. **Discover** - Gets repository tree via GitHub API
3. **Fetch** - Downloads relevant source files (skips binaries, build artifacts, etc.)
4. **Chunk** - Splits files into meaningful chunks (functions/classes when possible)
5. **Embed** - Generates embeddings using local sentence-transformers
6. **Store** - Persists chunks and embeddings to SQLite + vector index

### Chat/RAG
1. **Query** - Embeds your question
2. **Retrieve** - Finds most relevant chunks via vector similarity + keyword matching
3. **Generate** - Sends context to LLM with citations
4. **Answer** - Returns grounded answer with file paths and line numbers

## Performance

- Uses async I/O and bounded concurrency
- Caches embeddings by content hash
- Persists indexes to avoid reprocessing
- Batch processing for efficiency
- Small local embedding model (all-MiniLM-L6-v2) for speed

## Security Limitations

- **Public repos only** in current version
- Repository contents treated as untrusted data (not executed)
- No authentication/authorization
- API keys stored in environment only
- CORS restricted to localhost

## Troubleshooting

**Ollama not connecting:**
- Ensure Ollama is running: `ollama serve`
- Check it's on `http://localhost:11434`
- Verify model is installed: `ollama list`

**Gemini errors:**
- Check API key is valid
- Verify you have quota remaining
- Check model name is correct

**Slow indexing:**
- First run downloads embedding model (~80MB)
- Large repos take longer
- GitHub API rate limits apply without token

**Frontend can't connect to backend:**
- Ensure backend is running on port 8000
- Check CORS settings
- Verify API base URL in frontend config

## Limitations

- Public GitHub repositories only
- No GPU required but helps with large models
- Very large monorepos may hit limits
- Some binary/obfuscated files skipped
- No real-time repo updates (manual reindex needed)

## Phase 2 — import and query a repository offline

Phase 2 runs separately on port `8001` and needs only the Python standard
library:

```bash
python -m phase2     # http://127.0.0.1:8001
```

Use the **Add repository** panel to import one of:

| Source | What happens | Network |
|---|---|---|
| Public GitHub HTTPS URL | `git clone --depth 1` into a temporary folder, then index it | Yes, once |
| Local folder | Index the folder directly (read-only) | No |
| Local ZIP | Safely extract into a temp folder, then index it | No |

The importer:

- accepts only `https://github.com/<owner>/<repo>` URLs and rejects malformed
  URLs, credential-bearing URLs, other hosts, query strings, and fragments;
- runs Git through an argument list (`shell=False`), with terminal prompts
  disabled, so repository input cannot inject shell commands;
- skips `.git`, dependency folders, virtualenvs, build output, caches, binaries,
  `.env` files, and files that look like secrets;
- enforces file-count and size limits and rejects unsafe ZIP paths;
- stores metadata in the existing `data/reporag.db` under new `phase2_*` tables,
  leaving the Phase 1 tables untouched;
- rejects duplicate imports and keeps each repository's facts isolated.

After indexing you can ask, for example:

- "show the structure of owner/repo"
- "list the src directory in owner/repo"
- "find files matching *.py in owner/repo"
- "explain file src/app.py in owner/repo"
- "find functions named main in owner/repo"
- "summarize the architecture of owner/repo"
- "what dependencies does owner/repo use"

When the index has no evidence, Phase 2 says so instead of guessing. See
[`phase2/README.md`](phase2/README.md) for the full API and design.
