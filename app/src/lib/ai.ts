import { request } from './api';

export const translate = (text: string, to: 'te' | 'en') =>
  request<{ text: string }>('/ai/translate', { method: 'POST', json: { text, to } });
