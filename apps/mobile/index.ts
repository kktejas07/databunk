import { registerRootComponent } from 'expo';
import { Platform } from 'react-native';
import App from './App';

// Brand fonts for the web build (Sora for headings, Manrope for body text).
// Native builds keep the system font, so no font package is needed.
if (Platform.OS === 'web' && typeof document !== 'undefined') {
  const link = document.createElement('link');
  link.rel = 'stylesheet';
  link.href =
    'https://fonts.googleapis.com/css2?family=Manrope:wght@400;500;600;700;800&family=Sora:wght@600;700;800&display=swap';
  document.head.appendChild(link);
}

// Registers the app for both Expo Go / native builds and the web export.
registerRootComponent(App);
