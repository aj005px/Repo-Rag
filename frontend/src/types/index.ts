export interface Message {
  id: string;
  role: 'user' | 'assistant';
  content: string;
  citations?: any[];
  timestamp: Date;
}

