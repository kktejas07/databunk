import { Platform } from 'react-native';

// Matches the app screens in the design: light ground, ink cards, royal-blue actions.
export const colors = {
  ground: '#F6F6FB',
  ink: '#12142B',
  panel: '#1D2042',
  text: '#12142B',
  muted: '#4A5B6C',
  border: '#D9E1E8',
  card: '#FFFFFF',
  primary: '#3B4BDB',
  periwinkle: '#8B9CFF',
  track: '#E6E9F5',
  onInkMuted: '#A9AED0',
  warnBg: '#FFF4E5',
  warnBorder: '#F0C58A',
  warnText: '#7A4100',
  danger: '#B42318',
  dangerBg: '#FDEEEC',
  good: '#0B6B43',
  goodBg: '#E6F5EC',
  tint: '#EEF0FE',
  white: '#FFFFFF',
};

export const fonts = {
  body: Platform.select({ web: "Manrope, system-ui, sans-serif", ios: 'System', android: 'sans-serif', default: 'System' }),
  heading: Platform.select({ web: "Sora, Manrope, system-ui, sans-serif", ios: 'System', android: 'sans-serif', default: 'System' }),
};
