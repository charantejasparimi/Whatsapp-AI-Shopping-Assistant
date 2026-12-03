import { request } from './api';

export type PostDraft = {
  brand: string | null;
  code: string | null;
  title_en: string | null;
  fabric: string | null;
  price: number | null;
  market_price: boolean;
  sizes: string[];
  colours: string[];
  min_order: number | null;
  filled: string[];
};

export const parsePost = (text: string) =>
  request<PostDraft>('/ai/whatsapp-parse', { method: 'POST', json: { text } });

export const translate = (text: string, to: 'te' | 'en') =>
  request<{ text: string }>('/ai/translate', { method: 'POST', json: { text, to } });
