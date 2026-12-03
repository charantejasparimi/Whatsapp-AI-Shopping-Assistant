import { createInstance } from 'i18next';
import { initReactI18next } from 'react-i18next';

import { prefs } from '@/lib/storage';

import en from './en.json';
import te from './te.json';

export const LANGUAGES = ['en', 'te'] as const;
export type Language = (typeof LANGUAGES)[number];

const KEY = 'language';

const i18n = createInstance();

// English by default; the owner's choice is remembered across restarts and reloads.
void i18n.use(initReactI18next).init({
  resources: { en: { translation: en }, te: { translation: te } },
  lng: 'en',
  fallbackLng: 'en',
  interpolation: { escapeValue: false },
  returnNull: false,
});

export async function restoreLanguage(): Promise<void> {
  const saved = await prefs.get(KEY).catch(() => null);
  if (saved === 'en' || saved === 'te') await i18n.changeLanguage(saved);
}

export async function setLanguage(lang: Language): Promise<void> {
  await i18n.changeLanguage(lang);
  await prefs.set(KEY, lang).catch(() => undefined);
}

export default i18n;
