import React, { useState } from 'react';
import TopNav from './components/TopNav';
import Sidebar from './components/Sidebar';
import IndexRepository from './components/IndexRepository';
import ChatInterface from './components/ChatInterface';
import { Repository } from './services/api';

const App: React.FC = () => {
  const [selectedRepo, setSelectedRepo] = useState<Repository | null>(null);
  const [showIndex, setShowIndex] = useState(false);

  const handleIndexed = (repo: any) => {
    // Reload repo info
    setShowIndex(false);
    // For simplicity, just switch to chat view
    // In a real app, we'd fetch the repo details
    setSelectedRepo({
      repo_id: repo.repo_id,
      owner: repo.owner || '',
      name: repo.name || '',
      full_name: repo.full_name || '',
      default_branch: 'main',
      commit_sha: '',
      indexed_at: new Date().toISOString(),
      file_count: repo.file_count,
      chunk_count: repo.chunk_count,
      duration_seconds: repo.duration_seconds,
    } as Repository);
  };

  const handleNewRepo = () => {
    setSelectedRepo(null);
    setShowIndex(true);
  };

  return (
    <div className="h-screen flex flex-col">
      <TopNav selectedRepo={selectedRepo} onOpenSettings={() => {}} />
      <div className="flex flex-1 overflow-hidden">
        <Sidebar
          selectedRepo={selectedRepo}
          onSelectRepo={setSelectedRepo}
          onNewRepo={handleNewRepo}
        />
        <main className="flex-1 overflow-hidden bg-[#f6f8fa]">
          {showIndex && !selectedRepo ? (
            <IndexRepository onIndexed={handleIndexed} />
          ) : selectedRepo ? (
            <ChatInterface repoId={selectedRepo.repo_id} owner={selectedRepo.owner} repo={selectedRepo.name} />
          ) : (
            <div className="flex items-center justify-center h-full">
              <div className="text-center text-gray-500">
                <p className="mb-4">Select a repository from the sidebar or index a new one</p>
                <button onClick={handleNewRepo} className="btn-primary">
                  Index Repository
                </button>
              </div>
            </div>
          )}
        </main>
      </div>
    </div>
  );
};

export default App;

