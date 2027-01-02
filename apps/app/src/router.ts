import { useCallback, useEffect, useRef, useState } from 'react';
import { BackHandler, Platform } from 'react-native';

/** The screens. `check` and `move` belong to one connected account, `plan` to one move. `upload` with an id continues that upload. */
export type Route = { name: 'accounts' | 'upload' | 'moves' | 'devices' | 'team' | 'account' | 'password' } | { name: 'check' | 'move' | 'plan' | 'upload'; id: string };
export const HOME: Route = { name: 'accounts' };
const PLAIN = ['accounts', 'upload', 'moves', 'devices', 'team', 'account', 'password'];
const web = Platform.OS === 'web';

export const pathOf = (r: Route) => `#/${r.name}${'id' in r ? `/${encodeURIComponent(r.id)}` : ''}`;

function read(): Route {
  const [name, id] = (/^#\/(.+)$/.exec(window.location.hash)?.[1] ?? '').split('/');
  if (PLAIN.includes(name) && !(name === 'upload' && id)) return { name } as Route;
  if ((name !== 'check' && name !== 'move' && name !== 'plan' && name !== 'upload') || !id) return HOME;
  try { return { name, id: decodeURIComponent(id) }; } catch { return HOME; }
}

/** On the web the screen is in the address, so Back, Forward and reloading work. On phones the system's back button goes one screen back. */
export function useRouter() {
  const [route, setRoute] = useState<Route>(() => (web ? read() : HOME));
  const past = useRef<Route[]>([]);

  const go = useCallback((next: Route) => {
    setRoute((now) => {
      if (pathOf(now) !== pathOf(next)) past.current.push(now);
      return next;
    });
    if (web && window.location.hash !== pathOf(next)) window.history.pushState({}, '', pathOf(next));
  }, []);
  /** Forgets where we were, for signing out. */
  const reset = useCallback(() => {
    past.current = [];
    setRoute(HOME);
    if (web && window.location.hash.startsWith('#/')) window.history.replaceState({}, '', window.location.pathname);
  }, []);

  useEffect(() => {
    if (web) {
      const onMove = () => setRoute(read());
      window.addEventListener('popstate', onMove);
      return () => window.removeEventListener('popstate', onMove);
    }
    const sub = BackHandler.addEventListener('hardwareBackPress', () => {
      const last = past.current.pop();
      if (last) setRoute(last);
      return !!last;             // false: the system closes the app
    });
    return () => sub.remove();
  }, []);

  return { route, go, reset };
}
