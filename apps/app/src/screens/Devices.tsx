import { useCallback, useEffect, useRef, useState } from 'react';
import { Platform, TextInput, View } from 'react-native';
import { Device, Pairing, claimPairing, createPairing, listDevices, readPairing, registerDevice } from '../api';
import { devicePublicKey, pairedSession, rememberDevice, thisDeviceId, thisPlatform } from '../deviceKeys';
import { bytes } from '../format';
import { colors } from '../theme';
import { Body, Button, Card, ErrorText, H1 } from '../ui';

const msg = (e: unknown) => (e instanceof Error ? e.message : 'Something went wrong');
type Paired = { name: string; number: string };

export function DevicesScreen({ onBack }: { onBack: () => void }) {
  const [devices, setDevices] = useState<Device[] | null>(null);
  const [me, setMe] = useState<string | null>(null);
  const [name, setName] = useState(Platform.OS === 'web' ? 'This computer' : 'This phone');
  const [code, setCode] = useState<{ pairing: string; code: string; until: number } | null>(null);
  const [entered, setEntered] = useState('');
  const [paired, setPaired] = useState<Paired | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const timer = useRef<ReturnType<typeof setInterval> | null>(null);
  const [left, setLeft] = useState(0);

  const load = useCallback(async () => {
    try { setDevices(await listDevices()); setMe(await thisDeviceId()); } catch (e) { setError(msg(e)); }
  }, []);
  useEffect(() => { void load(); return () => { if (timer.current) clearInterval(timer.current); }; }, [load]);

  const myDevice = devices?.find((d) => d.id === me) ?? null;
  const nameOf = (id: string | null) => devices?.find((d) => d.id === id)?.name ?? 'the other device';

  async function register() {
    setBusy(true); setError(null);
    try { const d = await registerDevice(name.trim() || 'My device', thisPlatform()); await rememberDevice(d.id); await load(); }
    catch (e) { setError(msg(e)); } finally { setBusy(false); }
  }

  async function showCode() {
    if (!myDevice) return;
    setBusy(true); setError(null); setPaired(null);
    try {
      const pubkey = await devicePublicKey();
      const p = await createPairing(myDevice.id, pubkey);
      const until = Date.now() + p.expires_in * 1000;
      setCode({ pairing: p.pairing_id, code: p.code, until });
      if (timer.current) clearInterval(timer.current);
      timer.current = setInterval(async () => {
        setLeft(Math.max(0, Math.round((until - Date.now()) / 1000)));
        try {
          const s: Pairing = await readPairing(p.pairing_id);
          if (s.status === 'claimed' && s.target_public_key) {
            if (timer.current) clearInterval(timer.current);
            const fresh = await listDevices();            // the other device registered after this list was loaded
            setDevices(fresh);
            setPaired({ name: fresh.find((d) => d.id === s.target_device_id)?.name ?? 'the other device', number: (await pairedSession(s.target_public_key, p.pairing_id)).number });
            setCode(null);
          } else if (s.expired || Date.now() > until) {
            if (timer.current) clearInterval(timer.current);
            setCode(null); setError('The code expired. Show a new one.');
          }
        } catch { /* try again on the next tick */ }
      }, 2000);
    } catch (e) { setError(msg(e)); } finally { setBusy(false); }
  }

  async function enterCode() {
    if (!myDevice) return;
    setBusy(true); setError(null); setPaired(null);
    try {
      const pubkey = await devicePublicKey();
      const r = await claimPairing(entered.replace(/\s/g, ''), myDevice.id, pubkey);
      if (!r.source_public_key) throw new Error('The other device did not share a key. Show a new code there.');
      setPaired({ name: nameOf(r.source_device_id), number: (await pairedSession(r.source_public_key, r.pairing_id)).number });
      setEntered('');
    } catch (e) { setError(msg(e)); } finally { setBusy(false); }
  }

  return (
    <View style={{ gap: 16 }}>
      <Button kind="secondary" label="Back" onPress={onBack} />
      <H1>Your devices</H1>
      <Body muted>Pair two devices once with a 6-digit code. Each device keeps its own private key and only shares the public half, so the server cannot read what passes between them.</Body>
      <ErrorText message={error} />

      {devices && !myDevice && (
        <Card>
          <Body style={{ fontWeight: '700' }}>Add this device</Body>
          <TextInput accessibilityLabel="Device name" value={name} onChangeText={setName}
            style={{ borderWidth: 1, borderColor: colors.border, borderRadius: 12, padding: 12, fontSize: 16, color: colors.ink }} />
          <Button label="Register this device" onPress={register} busy={busy} />
        </Card>
      )}

      {devices?.map((d) => (
        <Card key={d.id}>
          <Body style={{ fontWeight: '700' }}>{d.name}{d.id === me ? '  ·  this device' : ''}</Body>
          <Body muted style={{ fontSize: 13 }}>{d.platform}{d.storage_total ? ` · ${bytes(d.storage_free)} free of ${bytes(d.storage_total)}` : ''}</Body>
        </Card>
      ))}

      {myDevice && (
        <>
          <Card>
            <Body style={{ fontWeight: '700' }}>Pair with another device</Body>
            {code ? (
              <>
                <Body muted>Enter this code on the other device:</Body>
                <Body style={{ fontSize: 40, lineHeight: 46, fontWeight: '700', letterSpacing: 6 }}>{code.code}</Body>
                <Body muted style={{ fontSize: 13 }}>Expires in {left || '…'} seconds. Waiting for the other device.</Body>
              </>
            ) : (
              <Button label="Show a code" onPress={showCode} busy={busy} />
            )}
            <Body muted style={{ fontSize: 13 }}>Or enter a code from the other device:</Body>
            <TextInput accessibilityLabel="Code from the other device" value={entered} onChangeText={setEntered} keyboardType="number-pad" maxLength={7} placeholder="6-digit code"
              style={{ borderWidth: 1, borderColor: colors.border, borderRadius: 12, padding: 12, fontSize: 18, color: colors.ink }} />
            <Button kind="secondary" label="Pair with this code" onPress={enterCode} busy={busy} disabled={entered.replace(/\s/g, '').length !== 6} />
          </Card>
          {paired && (
            <Card>
              <Body style={{ fontWeight: '700' }}>Paired with {paired.name}</Body>
              <Body muted>Check that this number is the same on both devices. If it differs, do not use this pairing.</Body>
              <Body style={{ fontSize: 32, lineHeight: 38, fontWeight: '700', letterSpacing: 4 }}>{paired.number}</Body>
            </Card>
          )}
        </>
      )}
    </View>
  );
}
