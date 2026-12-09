import { Platform } from 'react-native';

export const colors = {
  background: '#06080F',
  text: '#F4F6FF',
  textMuted: '#98A2BE',
  textFaint: '#6C7692',
  accent: '#8B6CFF',
  accentAlt: '#22D3EE',
  surface: 'rgba(255, 255, 255, 0.04)',
  surfaceStrong: 'rgba(255, 255, 255, 0.07)',
  border: 'rgba(255, 255, 255, 0.10)',
  borderStrong: 'rgba(255, 255, 255, 0.18)',
  success: '#34D399',
  danger: '#FB7185',
  white: '#FFFFFF',
};

export const fontFamily = Platform.select({
  web: "-apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, Helvetica, Arial, sans-serif",
  ios: 'System',
  android: 'sans-serif',
  default: 'System',
});

export const monoFontFamily = Platform.select({
  web: "'SF Mono', SFMono-Regular, ui-monospace, Menlo, Consolas, monospace",
  ios: 'Menlo',
  android: 'monospace',
  default: 'monospace',
});

export const layout = {
  maxWidth: 620,
  radius: 28,
};
