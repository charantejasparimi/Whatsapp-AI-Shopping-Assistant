// Size buttons per clothing type, chosen by the owner in Manage dropdowns.
// Stored on the server as a plain list (e.g. ["S","M","L","XL","2XL"]); null = automatic.
import { quickSizesFor } from '@/components/stock-sizes-grid';

export type SizeMode = 'auto' | 'letters' | 'waist' | 'free';
export const LETTER_RANGE = ['XS', 'S', 'M', 'L', 'XL', '2XL', '3XL', '4XL', '5XL'];
export const WAIST_RANGE = ['24', '26', '28', '30', '32', '34', '36', '38', '40', '42', '44'];
export const FREE = ['FREE SIZE'];

export type SizeChoice = { mode: SizeMode; from: string; to: string };

export function rangeOf(mode: SizeMode): string[] {
  return mode === 'letters' ? LETTER_RANGE : mode === 'waist' ? WAIST_RANGE : [];
}

/** The list to save for a choice; null for automatic. */
export function buildSizes(c: SizeChoice): string[] | null {
  if (c.mode === 'auto') return null;
  if (c.mode === 'free') return FREE;
  const r = rangeOf(c.mode);
  let a = r.indexOf(c.from);
  let b = r.indexOf(c.to);
  if (a < 0) a = 0;
  if (b < 0) b = r.length - 1;
  if (a > b) [a, b] = [b, a];
  return r.slice(a, b + 1);
}

/** Read a saved list back into the editor's format + range. */
export function choiceFrom(sizes: string[] | null | undefined, categoryName: string): SizeChoice {
  if (!sizes?.length) {
    const auto = quickSizesFor(categoryName);
    return { mode: 'auto', from: auto[0], to: auto[auto.length - 1] };
  }
  if (sizes.length === 1 && /^FREE/i.test(sizes[0])) return { mode: 'free', from: '', to: '' };
  const mode: SizeMode = sizes.every((s) => /^\d+$/.test(s)) ? 'waist' : 'letters';
  return { mode, from: sizes[0], to: sizes[sizes.length - 1] };
}

/** Short label for the list row: "S–3XL", "28–40", "Free size", or the automatic range. */
export function sizeSummary(sizes: string[] | null | undefined, categoryName: string, freeLabel: string): string {
  const list = sizes?.length ? sizes : quickSizesFor(categoryName);
  if (list.length === 1) return /^FREE/i.test(list[0]) ? freeLabel : list[0];
  return `${list[0]}–${list[list.length - 1]}`;
}
