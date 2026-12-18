import React from 'react';
import { GitBranch, Settings, Activity } from 'lucide-react';
import { Repository } from '../services/api';

interface TopNavProps {
  selectedRepo: Repository | null;
  onOpenSettings: () => void;
}

const TopNav: React.FC<TopNavProps> = ({ selectedRepo, onOpenSettings }) => {
  return (
    <div className="h-14 bg-[#24292f] text-white flex items-center px-4 justify-between border-b border-gray-700">
      <div className="flex items-center gap-4">
        <div className="flex items-center gap-2">
          <GitBranch size={20} />
          <span className="font-semibold text-lg">RepoRAG</span>
        </div>
        
        {selectedRepo && (
          <div className="flex items-center gap-2 text-sm text-gray-300">
            <span>/</span>
            <span className="text-white">{selectedRepo.owner}</span>
            <span>/</span>
            <span className="text-white font-medium">{selectedRepo.name}</span>
          </div>
        )}
      </div>

      <div className="flex items-center gap-4">
        <div className="flex items-center gap-2 text-xs text-gray-400">
          <Activity size={14} className="text-green-400" />
          <span>Ready</span>
        </div>
        
        <button
          onClick={onOpenSettings}
          className="p-2 hover:bg-gray-700 rounded transition-colors"
          title="Settings"
        >
          <Settings size={18} />
        </button>
      </div>
    </div>
  );
};

export default TopNav;

