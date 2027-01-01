import { useCallback, useEffect, useState } from 'react';
import { Linking, Platform, Pressable, Text, View } from 'react-native';
import { Connection, ProviderInfo, connectServer, disconnect, listConnections, listProviders, s3Start, s3Verify } from '../api';
import { Connected, connectAccount } from '../connectAccount';
import { providerName } from '../format';
import { Icon } from '../Icon';
import { Route } from '../router';
import { colors, fonts } from '../theme';
import { Body, Button, Card, Columns, Confirm, Empty, ErrorText, Field, H1, H2, Loading, Note, Option, Tag, TextButton } from '../ui';

/** Where people see and end an app's access themselves. */
const ACCESS_PAGE: Record<string, string> = {
  google_drive: 'https://myaccount.google.com/connections',
  dropbox: 'https://www.dropbox.com/account/connected_apps',
};

type Access = Connection['access'];
type OAuthProvider = 'google_drive' | 'onedrive' | 'dropbox';
const isOAuth = (c: Connection) => ['google_drive', 'onedrive', 'dropbox'].includes(c.provider);

/** `notice` is what happened at the provider's own page, which the person has just come back from. */
export function ConnectionsScreen({ admin, notice, onNotice, go }: { admin: boolean; notice: Connected | null; onNotice: (n: Connected | null) => void; go: (r: Route) => void }) {
  const [items, setItems] = useState<Connection[] | null>(null);
  const [providers, setProviders] = useState<ProviderInfo[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [access, setAccess] = useState<Access>('read');
  const [busy, setBusy] = useState<string | null>(null);
  const [unconfirmed, setUnconfirmed] = useState<Connection | null>(null);
  const [picked, setPicked] = useState<ProviderInfo | null>(null);

  const load = useCallback(async () => {
    setError(null);
    try {
      const [all, kinds] = await Promise.all([listConnections(), admin ? listProviders() : []]);
      setItems(all); setProviders(kinds);
    } catch (e) { setError(msg(e)); }
  }, [admin]);
  useEffect(() => { void load(); }, [load]);

  /** The provider shows its own sign-in page. We never see the password. */
  async function signIn(provider: OAuthProvider, how: Access, key: string) {
    setBusy(key); setError(null); onNotice(null);
    try {
      const r = await connectAccount(provider, how);
      if (!r) return;                 // web: this page is being left, so the button stays busy
      onNotice(r);
      await load();
    } catch (e) { setError(msg(e)); }
    setBusy(null);
  }

  async function remove(c: Connection) {
    setBusy(c._id); setUnconfirmed(null); onNotice(null);
    try {
      const { revoked } = await disconnect(c._id);
      if (!revoked) setUnconfirmed(c);
      await load();
    }
    catch (e) { setError(msg(e)); }
    finally { setBusy(null); }
  }

  function choose(p: ProviderInfo) {
    setError(null);
    if (p.kind === 'oauth') { setPicked(null); void signIn(p.id as OAuthProvider, access, p.id); } else setPicked(p);
  }
  const ready = providers?.filter((p) => p.available) ?? [];
  const names = (soon: boolean) => providers?.filter((p) => !p.available && (p.kind === 'device') === soon).map((p) => p.label).join(', ');

  return (
    <View style={{ gap: 16 }}>
      <H1>Cloud accounts</H1>
      <Body muted>{admin ? 'Connect an account, then check it before you move anything.' : 'Your admins connect the accounts. Pick one to check it and plan a move.'} A check only reads file details. It never downloads, changes or deletes files.</Body>
      {notice && <Note tone={notice.ok ? 'good' : 'bad'}>{notice.message}</Note>}
      <ErrorText message={error} />
      {error && !items && <Button kind="secondary" label="Try again" onPress={load} />}
      {unconfirmed && (
        <Note tone="warn">
          <Body style={{ color: colors.warnText }}>We deleted our access to {unconfirmed.account ?? 'this account'}, but {providerName(unconfirmed.provider)} did not confirm that it ended the access too. Please remove Databunk there yourself.</Body>
          {!!ACCESS_PAGE[unconfirmed.provider] && <Button kind="secondary" label={`Open ${providerName(unconfirmed.provider)} settings`} onPress={() => { void Linking.openURL(ACCESS_PAGE[unconfirmed.provider]!); }} />}
        </Note>
      )}
      {!items && !error && <Loading />}
      {items?.length === 0 && (admin
        ? (
          <Card style={{ padding: 24 }}>
            <H2>Your first move takes three steps</H2>
            <Body>1. Connect the account your files are in. “Read only” is enough.</Body>
            <Body>2. Connect the account they should go to, with “Read and write”.</Body>
            <Body>3. Check the first account and plan the move. Nothing is copied until you approve the plan.</Body>
          </Card>
        )
        : <Empty title="No accounts yet" text="Ask an admin of your workspace to connect one." />)}
      <Columns>{items?.map((c) => (
        <Card key={c._id}>
          <View style={{ flexDirection: 'row', gap: 12, alignItems: 'center' }}>
            <View style={{ width: 44, height: 44, borderRadius: 12, backgroundColor: colors.tint, alignItems: 'center', justifyContent: 'center' }}><Icon name={isOAuth(c) ? 'cloud' : 'server'} color={colors.primary} /></View>
            <View style={{ flex: 1 }}><H2>{c.account ?? 'Account'}</H2>
              <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: 8, alignItems: 'center' }}><Body muted>{providerName(c.provider)}</Body><Tag tone={c.status === 'connected' ? 'info' : 'warn'} label={c.status === 'needs_reconnect' ? 'Sign-in ended' : c.status === 'pending' ? 'Not finished' : c.access === 'full' ? 'Read and write' : 'Read only'} /></View>
            </View>
          </View>
          {c.status === 'needs_reconnect' && <Body style={{ color: colors.warnText }}>{admin ? 'Sign in to the same account again to carry on. Your moves are kept.' : 'Ask an admin to sign in to it again. Your moves are kept.'}</Body>}
          {admin && c.status === 'pending' && <Body style={{ color: colors.warnText }}>Setup not finished. Disconnect it and start again, or finish the steps in AWS.</Body>}
          {c.status === 'connected' && <Button label="Check this drive" onPress={() => go({ name: 'check', id: c._id })} />}
          {admin && c.status === 'needs_reconnect' && isOAuth(c) && <Button label="Sign in again" onPress={() => signIn(c.provider as OAuthProvider, c.access, c._id)} busy={busy === c._id} />}
          {admin && <Confirm label="Disconnect" question="Disconnect this account? Databunk loses its access, so a copy from or to it cannot finish. Your files stay where they are." yes="Disconnect" onYes={() => remove(c)} busy={busy === c._id} />}
        </Card>
      ))}</Columns>
      {admin && items && providers && <Card>
        <H2>{items.length ? 'Connect another account' : 'Connect an account'}</H2>
        <Body>What should Databunk be able to do there?</Body>
        <Option title="Read only" hint="Check it, and copy files out of it." on={access === 'read'} onPress={() => setAccess('read')} />
        <Option title="Read and write" hint="Also copy files into it. The account your files go to needs this." on={access === 'full'} onPress={() => setAccess('full')} />
        <Body>Where is the account?</Body>
        <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: 10 }}>
          {ready.map((p) => (
            <Pressable key={p.id} accessibilityRole="button" accessibilityLabel={`Connect ${p.label}`} disabled={!!busy} onPress={() => choose(p)}
              style={{ flexGrow: 1, flexBasis: 220, minHeight: 72, padding: 14, borderRadius: 12, borderWidth: picked?.id === p.id ? 2 : 1, flexDirection: 'row', gap: 12, alignItems: 'center',
                borderColor: picked?.id === p.id ? colors.primary : colors.border }}>
              <Icon name={p.kind === 'oauth' ? 'cloud' : 'server'} color={colors.primary} />
              <View style={{ flex: 1 }}>
                <Text style={{ fontFamily: fonts.body, fontSize: 15, fontWeight: '700', color: colors.text }}>{busy === p.id ? 'Opening…' : p.label}</Text>
                <Text style={{ fontFamily: fonts.body, fontSize: 13, color: colors.muted }}>{p.note}</Text>
              </View>
            </Pressable>
          ))}
        </View>
        {!!names(false) && <Body muted style={{ fontSize: 13 }}>Not set up on this server yet: {names(false)}.</Body>}
        {!!names(true) && <Body muted style={{ fontSize: 13 }}>Coming soon: {names(true)}.</Body>}
        {picked?.kind === 'aws_role' && <S3Form access={access} onDone={() => { setPicked(null); void load(); }} onError={setError} />}
        {picked?.kind === 'password' && <ServerForm key={picked.id} provider={picked.id as 'sftp' | 'webdav'} access={access} onDone={() => { setPicked(null); void load(); }} onError={setError} />}
        {picked && <ErrorText message={error} />}
      </Card>}
      {!!items?.length && <TextButton label="Refresh" onPress={load} />}
    </View>
  );
}

const msg = (e: unknown) => (e instanceof Error ? e.message : 'Something went wrong');

/** Amazon S3: no keys are shared. The person creates a role in their own account from a template we write, then pastes its address. */
function S3Form({ access, onDone, onError }: { access: Access; onDone: () => void; onError: (m: string | null) => void }) {
  const [bucket, setBucket] = useState('');
  const [prefix, setPrefix] = useState('');
  const [region, setRegion] = useState('us-east-1');
  const [setup, setSetup] = useState<{ id: string; template: string } | null>(null);
  const [arn, setArn] = useState('');
  const [busy, setBusy] = useState(false);

  async function begin() {
    setBusy(true); onError(null);
    try { const r = await s3Start({ bucket: bucket.trim(), prefix: prefix.trim(), region: region.trim(), access }); setSetup({ id: r.connection_id, template: r.template }); }
    catch (e) { onError(msg(e)); } finally { setBusy(false); }
  }
  async function verify() {
    if (!setup) return;
    setBusy(true); onError(null);
    try { await s3Verify(setup.id, arn.trim()); onDone(); }
    catch (e) { onError(msg(e)); } finally { setBusy(false); }
  }

  if (!setup) {
    return (
      <View style={{ gap: 10 }}>
        <Body muted>No keys are shared. You create a role in your own AWS account that only lets Databunk {access === 'full' ? 'read and write' : 'read'} this one bucket. Delete the role any time to remove all access.</Body>
        <Field label="Bucket name" value={bucket} onChangeText={setBucket} placeholder="my-company-files" />
        <Field label="Folder inside the bucket (optional)" value={prefix} onChangeText={setPrefix} placeholder="projects/2024" />
        <Field label="Region" value={region} onChangeText={setRegion} placeholder="us-east-1" />
        <Button label="Next: get the AWS template" onPress={begin} busy={busy} disabled={bucket.trim().length < 3} />
      </View>
    );
  }
  return (
    <View style={{ gap: 10 }}>
      <H2>1. Create the role in AWS</H2>
      <Body muted>Open CloudFormation in your AWS account, choose Create stack, upload a template file and paste the text below into it. When the stack finishes, copy the RoleArn from its Outputs tab.</Body>
      <Text selectable style={{ fontFamily: Platform.OS === 'web' ? 'monospace' : undefined, fontSize: 11, color: colors.text, backgroundColor: colors.ground, padding: 10, borderRadius: 8 }}>{setup.template}</Text>
      <H2>2. Paste the role address</H2>
      <Field label="RoleArn" value={arn} onChangeText={setArn} placeholder="arn:aws:iam::123456789012:role/DatabunkAccess-…" />
      <Button label="Check and connect" onPress={verify} busy={busy} disabled={arn.trim().length < 20} />
    </View>
  );
}

/** SFTP and WebDAV: an address and a login. The server checks it works before saving, and stores it encrypted. */
function ServerForm({ provider, access, onDone, onError }: { provider: 'sftp' | 'webdav'; access: Access; onDone: () => void; onError: (m: string | null) => void }) {
  const [address, setAddress] = useState('');
  const [port, setPort] = useState('22');
  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  const [basePath, setBasePath] = useState('');
  const [busy, setBusy] = useState(false);
  const sftp = provider === 'sftp';

  async function save() {
    setBusy(true); onError(null);
    try {
      await connectServer({ provider, access, username: username.trim(), password, base_path: basePath.trim(),
        ...(sftp ? { host: address.trim(), port: Number(port) || 22 } : { url: address.trim() }) });
      setPassword(''); onDone();
    } catch (e) { onError(msg(e)); } finally { setBusy(false); }
  }

  return (
    <View style={{ gap: 10 }}>
      <Body muted>Your login is checked now, then stored encrypted on the server. It is never shown again.{sftp ? ' The server\'s identity is remembered, so a different server answering later is refused.' : ' Use an https:// address.'}</Body>
      <Field label={sftp ? 'Server address' : 'WebDAV address'} value={address} onChangeText={setAddress} keyboardType="url" placeholder={sftp ? 'files.example.com' : 'https://cloud.example.com/remote.php/dav/files/me'} />
      {sftp && <Field label="Port" value={port} onChangeText={setPort} keyboardType="number-pad" />}
      <Field label="Username" value={username} onChangeText={setUsername} />
      <Field label="Password" value={password} onChangeText={setPassword} secureTextEntry />
      <Field label="Folder to use (optional)" value={basePath} onChangeText={setBasePath} placeholder="/data" />
      <Button label="Check and connect" onPress={save} busy={busy} disabled={!address.trim() || !username.trim() || !password} />
    </View>
  );
}
