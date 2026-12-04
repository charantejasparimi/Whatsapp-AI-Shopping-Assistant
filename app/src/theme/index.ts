// "Midnight lime" theme: black-to-charcoal Stock, electric blue Orders, neon-lime accents.
export const colors = {
  ground: '#F6F7F2',
  ink: '#16181D',
  muted: '#646A5C',
  line: '#E3E6DC',
  border: '#D3D8C8',
  chip: '#ECEFE4',
  card: '#FFFFFF',
  stock: '#16181D',
  stockDeep: '#2A2F38', // text/accent on light backgrounds
  stockTint: '#EEF6D6', // selected chip / highlighted card on light backgrounds
  lime: '#C6F432', // neon accent (on dark, or as a fill with onLime text)
  onLime: '#1B2405',
  orders: '#2F7CF6',
  ordersDeep: '#1D5BC7',
  ordersTint: '#E3EDFE',
  ordersAccent: '#6FA8FF', // light blue for links/text on the dark Orders header
  ok: '#1E6B45',
  danger: '#B3261E',
  dangerBg: '#FBE4E2',
} as const;

// Header gradients (top-left -> bottom-right).
export const gradients = {
  stock: ['#16181D', '#2B313B'] as const,
  orders: ['#16181D', '#1E3A6E'] as const, // midnight blue: black -> navy
} as const;

export type Weight = 400 | 500 | 600 | 700;

// Each weight is its own font file, so pick the family by weight and language.
const families = {
  en: { 400: 'Inter_400Regular', 500: 'Inter_500Medium', 600: 'Inter_600SemiBold', 700: 'Inter_700Bold' },
  te: {
    400: 'NotoSansTelugu_400Regular',
    500: 'NotoSansTelugu_500Medium',
    600: 'NotoSansTelugu_600SemiBold',
    700: 'NotoSansTelugu_700Bold',
  },
} as const;

export function fontFamily(lang: string, weight: Weight): string {
  return lang === 'te' ? families.te[weight] : families.en[weight];
}
