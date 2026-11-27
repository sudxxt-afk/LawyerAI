// LawyerAI — дизайн-токены. Те же значения, что в веб-клиенте и API.md.
// Плоские цвета, без градиентов. Светлая тема — единственная.

export const colors = {
  bg: '#FFFFFF',
  bgMuted: '#F8F8FC',
  text: '#111827',
  secondary: '#4B5563',
  accent: '#4338CA',
  accentDark: '#312E81',
  accentLight: '#EEF0FF',
  border: '#E5E7EB',
  danger: '#DC2626',
  success: '#15803D',
  warning: '#B45309',
  bubbleUser: '#4338CA',
  bubbleUserText: '#FFFFFF',
  bubbleAssistant: '#F3F4F6',
  bubbleAssistantText: '#111827',
  inputBg: '#F8F8FC',
  placeholder: '#9CA3AF',
} as const;

export const radius = {
  sm: 8,
  md: 10,
  lg: 12,
  pill: 999,
} as const;

export const spacing = {
  xs: 4,
  sm: 8,
  md: 12,
  lg: 16,
  xl: 24,
  xxl: 32,
} as const;

export const typography = {
  title: { fontSize: 24, fontWeight: '700' as const, color: colors.text },
  subtitle: { fontSize: 17, fontWeight: '600' as const, color: colors.text },
  body: { fontSize: 16, color: colors.text },
  bodySmall: { fontSize: 14, color: colors.text },
  caption: { fontSize: 13, color: colors.secondary },
  captionSmall: { fontSize: 12, color: colors.secondary },
} as const;

export const shadows = {
  card: {
    shadowColor: '#111827',
    shadowOffset: { width: 0, height: 1 },
    shadowOpacity: 0.06,
    shadowRadius: 6,
    elevation: 2,
  },
} as const;
