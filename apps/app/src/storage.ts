import * as SecureStore from 'expo-secure-store';
import { Platform } from 'react-native';

// Sign-in tokens: the phone's secure storage on Android and iOS; the browser's storage on the web.
export async function saveTokens(t: { access: string; refresh: string }): Promise<void> {
  const v = JSON.stringify(t);
  if (Platform.OS === 'web') window.localStorage.setItem('databunk.tokens', v);
  else await SecureStore.setItemAsync('databunk.tokens', v);
}

export async function loadTokens(): Promise<{ access: string; refresh: string } | null> {
  const v = Platform.OS === 'web' ? window.localStorage.getItem('databunk.tokens') : await SecureStore.getItemAsync('databunk.tokens');
  return v ? JSON.parse(v) : null;
}

export async function clearTokens(): Promise<void> {
  if (Platform.OS === 'web') window.localStorage.removeItem('databunk.tokens');
  else await SecureStore.deleteItemAsync('databunk.tokens');
}
