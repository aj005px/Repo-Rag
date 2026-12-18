import React, { useState, useEffect } from 'react';
import { GitBranch, FolderGit2, Plus, Trash2, RefreshCw } from 'lucide-react';
import { repositoryApi, Repository } from '../services/api';

interface SidebarProps {
  selectedRepo: Repository | null;
  onSelectRepo: (repo: Repository) => void;
  onNewRepo: () => void;
}

const Sidebar: React.FC<SidebarProps> = ({ selectedRepo, onSelectRepo, onNewRepo }) => {
  const [repos, setRepos] = useState<Repository[]>([]);
  const [loading, setLoading] = useState(false);

  const loadRepos = async () => {
    setLoading(true);
    try {
      const data = await repositoryApi.list();
      setRepos(data);
    } catch (error) {
      console.error('Failed to load repos:', error);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadRepos();
  }, []);

  const handleDelete = async (e: React.MouseEvent, repoId: string) => {
    e.stopPropagation();
    if (confirm('Are you sure you want to delete this index?')) {
      try {
        await repositoryApi.delete(repoId);
        loadRepos();
        if (selectedRepo?.repo_id === repoId) {
          onNewRepo();
        }
      } catch (error) {
        console.error('Failed to delete repo:', error);
      }
    }
  };

  return (
    <div className="w-64 bg-white border-r border-github-border h-screen flex flex-col">
      <div className="p-4 border-b border-github-border">
        <button
          onClick={onNewRepo}
          className="w-full btn-primary flex items-center justify-center gap-2"
        >
          <Plus size={16} />
          Index Repository
        </button>
      </div>

      <div className="flex-1 overflow-y-auto">
        <div className="p-3">
          <div className="flex items-center justify-between mb-2">
            <h3 className="text-xs font-semibold text-gray-600 uppercase tracking-wide">
              Indexed Repositories
            </h3>
            <button
              onClick={loadRepos}
              className="p-1 hover:bg-gray-100 rounded"
              title="Refresh"
            >
              <RefreshCw size={14} className={loading ? 'animate-spin' : ''} />
            </button>
          </div>

          {repos.length === 0 && !loading && (
            <p className="text-xs text-gray-500 text-center py-4">
              No repositories indexed yet
            </p>
          )}

          <div className="space-y-1">
            {repos.map((repo) => (
              <div
                key={repo.repo_id}
                onClick={() => onSelectRepo(repo)}
                className={`p-2 rounded cursor-pointer group hover:bg-gray-100 ${
                  selectedRepo?.repo_id === repo.repo_id ? 'bg-blue-50 border border-blue-200' : ''
                }`}
              >
                <div className="flex items-start gap-2">
                  <FolderGit2 size={16} className="text-gray-600 mt-0.5 flex-shrink-0" />
                  <div className="flex-1 min-w-0">
                    <div className="text-sm font-medium text-gray-900 truncate">
                      {repo.name}
                    </div>
                    <div className="text-xs text-gray-500 truncate">
                      {repo.owner}
                    </div>
                    <div className="flex items-center gap-2 mt-1 text-xs text-gray-500">
                      <span>{repo.file_count} files</span>
                      <span>•</span>
                      <span>{repo.chunk_count} chunks</span>
                    </div>
                  </div>
                  <button
                    onClick={(e) => handleDelete(e, repo.repo_id)}
                    className="opacity-0 group-hover:opacity-100 p-1 hover:bg-red-100 rounded"
                    title="Delete"
                  >
                    <Trash2 size={14} className="text-red-600" />
                  </button>
                </div>
              </div>
            ))}
          </div>
        </div>
      </div>

      <div className="p-3 border-t border-github-border text-xs text-gray-500">
        <div className="flex items-center gap-1">
          <GitBranch size={12} />
          <span>RepoRAG v1.0</span>
        </div>
      </div>
    </div>
  );
};

export default Sidebar;

