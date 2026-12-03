// Colours and type from the Tailor Shop Admin design canvas.
export const colors = {
  ground: '#F5F3EE',
  ink: '#1C1B1A',
  muted: '#6A665E',
  line: '#E4E0D6',
  border: '#D8D3C7',
  chip: '#E9E5DA',
  card: '#FFFFFF',
  stock: '#B04A00',
  stockDeep: '#7A3300',
  orders: '#1F5FA8',
  ordersDeep: '#174A85',
  ok: '#1E6B45',
  danger: '#8E2A21',
  dangerBg: '#F8E4E1',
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
