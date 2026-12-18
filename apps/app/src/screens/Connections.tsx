import { useCallback, useEffect, useState } from 'react';
import { Linking, Platform, View } from 'react-native';
import * as WebBrowser from 'expo-web-browser';
import { Connection, disconnect, listConnections, startConnect } from '../api';
import { providerName } from '../format';
import { colors } from '../theme';
import { Body, Button, Card, Chip, ErrorText, H1, Row } from '../ui';

export function ConnectionsScreen({ onCheck, onSignOut }: { onCheck: (c: Connection) => void; onSignOut: () => void }) {
  const [items, setItems] = useState<Connection[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [access, setAccess] = useState<'read' | 'full'>('read');
  const [busy, setBusy] = useState<string | null>(null);

  const load = useCallback(async () => {
    try { setItems(await listConnections()); setError(null); }
    catch (e) { setError(e instanceof Error ? e.message : 'Could not load your accounts'); }
  }, []);
  useEffect(() => { void load(); }, [load]);

  async function connect(p: Connection['provider']) {
    setBusy(p); setError(null);
    try {
      const { authorize_url } = await startConnect(p, access);
      // Google and Microsoft show their own sign-in page. We never see the password.
      if (Platform.OS === 'web') await Linking.openURL(authorize_url);
      else await WebBrowser.openBrowserAsync(authorize_url);
      await load();
    } catch (e) { setError(e instanceof Error ? e.message : 'Could not start sign-in'); }
    finally { setBusy(null); }
  }

  async function remove(c: Connection) {
    setBusy(c._id);
    try { await disconnect(c._id); await load(); }
    catch (e) { setError(e instanceof Error ? e.message : 'Could not disconnect'); }
    finally { setBusy(null); }
  }

  return (
    <View style={{ gap: 16 }}>
      <H1>Your cloud accounts</H1>
      <Body muted>Connect an account, then check it before you move anything. A check only reads file details. It never downloads, changes or deletes files.</Body>
      <ErrorText message={error} />
      {items?.length === 0 && <Body muted>No accounts yet.</Body>}
      {items?.map((c) => (
        <Card key={c._id}>
          <Row left={<><Body style={{ fontWeight: '700' }}>{providerName(c.provider)}</Body><Body muted>{c.account ?? 'Account'} · {c.access === 'full' ? 'can read and write' : 'read only'}</Body></>} />
          {c.status === 'needs_reconnect' && <Body style={{ color: colors.warnText }}>Sign-in expired. Disconnect and connect again.</Body>}
          <View style={{ gap: 10 }}>
            <Button label="Check this drive" onPress={() => onCheck(c)} disabled={c.status !== 'connected'} />
            <Button kind="secondary" label="Disconnect" onPress={() => remove(c)} busy={busy === c._id} />
          </View>
        </Card>
      ))}
      <Card>
        <Body style={{ fontWeight: '700' }}>Add an account</Body>
        <View style={{ flexDirection: 'row', gap: 8, flexWrap: 'wrap' }}>
          <Chip label="Read only" on={access === 'read'} onPress={() => setAccess('read')} />
          <Chip label="Read and write" on={access === 'full'} onPress={() => setAccess('full')} />
        </View>
        <Body muted>{access === 'read' ? 'Enough to check and copy out of this account.' : 'Needed to copy into this account.'}</Body>
        <Button label="Connect Google Drive" onPress={() => connect('google_drive')} busy={busy === 'google_drive'} />
        <Button kind="secondary" label="Connect OneDrive" onPress={() => connect('onedrive')} busy={busy === 'onedrive'} />
        <Button kind="secondary" label="Refresh" onPress={load} />
      </Card>
      <Button kind="secondary" label="Sign out" onPress={onSignOut} />
    </View>
  );
}
