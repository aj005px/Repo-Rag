import React, { useState } from 'react';
import { GitBranch, Loader2, CheckCircle, AlertCircle } from 'lucide-react';
import { repositoryApi } from '../services/api';

interface IndexRepositoryProps {
  onIndexed: (repo: any) => void;
}

const IndexRepository: React.FC<IndexRepositoryProps> = ({ onIndexed }) => {
  const [url, setUrl] = useState('');
  const [loading, setLoading] = useState(false);
  const [status, setStatus] = useState<string>('');
  const [error, setError] = useState<string>('');

  const handleIndex = async () => {
    if (!url.trim()) return;
    
    setLoading(true);
    setError('');
    setStatus('Starting indexing...');
    
    try {
      const result = await repositoryApi.index(url);
      setStatus('Indexing complete!');
      setTimeout(() => {
        onIndexed(result);
      }, 1000);
    } catch (err: any) {
      setError(err.response?.data?.detail || err.message || 'Failed to index repository');
      setStatus('');
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="max-w-2xl mx-auto mt-12 p-6">
      <div className="text-center mb-8">
        <div className="flex items-center justify-center gap-2 mb-4">
          <GitBranch size={32} className="text-github-blue" />
          <h1 className="text-3xl font-bold">RepoRAG</h1>
        </div>
        <p className="text-gray-600">
          GitHub Repository RAG Assistant - Chat with any public repository
        </p>
      </div>

      <div className="card p-6">
        <h2 className="text-lg font-semibold mb-4">Index a Repository</h2>
        <p className="text-sm text-gray-600 mb-4">
          Paste a public GitHub repository URL to start
        </p>
        
        <div className="space-y-4">
          <input
            type="text"
            value={url}
            onChange={(e) => setUrl(e.target.value)}
            placeholder="https://github.com/owner/repo"
            className="input-field"
            disabled={loading}
          />
          
          <button
            onClick={handleIndex}
            disabled={!url.trim() || loading}
            className="w-full btn-primary flex items-center justify-center gap-2 disabled:opacity-50"
          >
            {loading ? (
              <>
                <Loader2 className="animate-spin" size={16} />
                Indexing...
              </>
            ) : (
              <>
                <GitBranch size={16} />
                Index Repository
              </>
            )}
          </button>
        </div>

        {status && (
          <div className="mt-4 flex items-center gap-2 text-green-700 bg-green-50 p-3 rounded border border-green-200">
            <CheckCircle size={16} />
            <span className="text-sm">{status}</span>
          </div>
        )}

        {error && (
          <div className="mt-4 flex items-center gap-2 text-red-700 bg-red-50 p-3 rounded border border-red-200">
            <AlertCircle size={16} />
            <span className="text-sm">{error}</span>
          </div>
        )}

        <div className="mt-6 pt-6 border-t border-github-border">
          <p className="text-xs font-medium text-gray-700 mb-2">Example:</p>
          <button
            onClick={() => setUrl('https://github.com/tiangolo/fastapi')}
            className="text-xs text-github-blue hover:underline font-mono"
          >
            https://github.com/tiangolo/fastapi
          </button>
        </div>
      </div>
    </div>
  );
};

export default IndexRepository;

