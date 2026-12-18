import { Platform } from 'react-native';

export const colors = {
  background: '#12142B',
  text: '#F4F6FF',
  textMuted: '#A9AED0',
  textFaint: '#8F95BD',
  accent: '#8B9CFF',
  accentAlt: '#3B4BDB',
  surface: 'rgba(255, 255, 255, 0.04)',
  surfaceStrong: 'rgba(255, 255, 255, 0.07)',
  border: 'rgba(255, 255, 255, 0.10)',
  borderStrong: 'rgba(255, 255, 255, 0.18)',
  success: '#34D399',
  danger: '#FB7185',
  white: '#FFFFFF',
};

export const fontFamily = Platform.select({
  // Manrope is loaded on the web in index.ts; native builds use the system font.
  web: "Manrope, -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, Helvetica, Arial, sans-serif",
  ios: 'System',
  android: 'sans-serif',
  default: 'System',
});

/** Headings and the wordmark. Sora on the web, the system font on native. */
export const headingFontFamily = Platform.select({
  web: "Sora, Manrope, -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif",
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
