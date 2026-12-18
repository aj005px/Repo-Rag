import axios from 'axios';

const API_BASE_URL = 'http://localhost:8000/api';

const api = axios.create({
  baseURL: API_BASE_URL,
  headers: {
    'Content-Type': 'application/json',
  },
});

export interface Repository {
  repo_id: string;
  owner: string;
  name: string;
  full_name: string;
  description?: string;
  default_branch: string;
  commit_sha: string;
  indexed_at: string;
  file_count: number;
  chunk_count: number;
  duration_seconds: number;
  languages?: Record<string, number>;
}

export interface FileInfo {
  path: string;
  language?: string;
  size: number;
  chunk_count: number;
}

export interface Citation {
  file_path: string;
  line_start: number;
  line_end: number;
  github_url: string;
  snippet?: string;
}

export interface ChatResponse {
  answer: string;
  citations: Citation[];
  retrieval_count: number;
  duration_seconds: number;
  model_used?: string;
}

export interface ProviderInfo {
  name: string;
  available: boolean;
  models: string[];
  default_model?: string;
}

export interface HealthResponse {
  status: string;
  embedding_status: string;
  selected_provider: string;
  provider_health: Record<string, boolean>;
  version: string;
}

export const repositoryApi = {
  index: async (repository_url: string) => {
    const response = await api.post('/repositories/index', { repository_url });
    return response.data;
  },
  list: async (): Promise<Repository[]> => {
    const response = await api.get('/repositories');
    return response.data;
  },
  get: async (repo_id: string) => {
    const response = await api.get(`/repositories/${repo_id}`);
    return response.data;
  },
  getFiles: async (repo_id: string): Promise<FileInfo[]> => {
    const response = await api.get(`/repositories/${repo_id}/files`);
    return response.data;
  },
  delete: async (repo_id: string) => {
    const response = await api.delete(`/repositories/${repo_id}`);
    return response.data;
  },
};

export const chatApi = {
  sendMessage: async (repo_id: string, question: string, history?: any[]) => {
    const response = await api.post(`/repositories/${repo_id}/chat`, {
      question,
      history,
    });
    return response.data as ChatResponse;
  },
  search: async (repo_id: string, query: string) => {
    const response = await api.post(`/repositories/${repo_id}/search?query=${encodeURIComponent(query)}`);
    return response.data;
  },
};

export const providerApi = {
  getProviders: async (): Promise<ProviderInfo[]> => {
    const response = await api.get('/providers');
    return response.data;
  },
  testProvider: async (provider: string, model?: string, api_key?: string) => {
    const response = await api.post('/providers/test', { provider, model, api_key });
    return response.data;
  },
};

export const healthApi = {
  check: async (): Promise<HealthResponse> => {
    const response = await api.get('/health');
    return response.data;
  },
};

export default api;

