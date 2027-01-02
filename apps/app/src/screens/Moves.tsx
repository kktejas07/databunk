import { useCallback, useEffect, useRef, useState } from 'react';
import { View } from 'react-native';
import { MoveRow, Report, cancelBackground, continueBackground, listMoves, readReport } from '../api';
import { bytes, count, providerName } from '../format';
import { LeftBehindCard } from '../LeftBehindCard';
import { colors } from '../theme';
import { Route } from '../router';
import { Bar, Body, Button, Card, Empty, ErrorText, Fact, H1, H2, Loading, Row, Tag, TextButton } from '../ui';

const msg = (e: unknown) => (e instanceof Error ? e.message : 'Something went wrong');
const label = (p: string | null) => (p === 'this_device' ? 'This device' : p === 'device' ? 'A paired device' : p ? providerName(p as never) : '');

function stateOf(m: MoveRow, sending: string | null): { text: string; short: string; tone: 'good' | 'warn' | 'bad' | 'info'; live: boolean; stopped: boolean } {
  const c = m.copy?.status;
  if (m.status === 'completed') return { text: 'Finished', short: 'Finished', tone: 'good', live: false, stopped: false };
  if (m.status === 'completed_with_errors') return { text: 'Finished, some files failed', short: 'Some failed', tone: 'bad', live: false, stopped: false };
  if (c === 'running') return { text: 'Copying on the server', short: 'Copying', tone: 'info', live: true, stopped: false };
  if (c === 'paused_quota') return { text: 'Paused by the provider’s limits. It resumes by itself', short: 'Paused', tone: 'warn', live: true, stopped: false };
  if (c === 'cancelling') return { text: 'Stopping…', short: 'Stopping', tone: 'warn', live: true, stopped: false };
  if (c === 'cancelled') return { text: 'Stopped', short: 'Stopped', tone: 'warn', live: false, stopped: true };
  if (c === 'interrupted') return { text: 'Interrupted by a server restart', short: 'Stopped', tone: 'warn', live: false, stopped: true };
  if (c === 'failed') return { text: 'Stopped with an error', short: 'Stopped', tone: 'bad', live: false, stopped: true };
  if (m.id === sending) return { text: 'Uploading from this device', short: 'Uploading', tone: 'info', live: true, stopped: false };
  if (m.uploading) return { text: 'Uploading in another window or on another device', short: 'Uploading', tone: 'info', live: true, stopped: false };
  if (m.status === 'transferring') return { text: m.from_device ? 'Upload not finished. Its checked files are kept' : 'Waiting to copy', short: 'Waiting', tone: 'info', live: false, stopped: false };
  if (m.status === 'planned' || m.status === 'approved') return { text: m.status === 'planned' ? 'Waiting for approval. Nothing was moved' : 'Approved. Nothing was moved yet', short: 'Plan ready', tone: 'info', live: false, stopped: false };
  return { text: 'The plan was never finished. Nothing was moved', short: 'Not started', tone: 'info', live: false, stopped: false };
}

/** What a move is waiting for from a person: its plan, or the files of an upload. Copies that stopped on the server continue by themselves from here. */
const waits = (m: MoveRow) => m.status === 'planned' || m.status === 'approved' || (m.status === 'transferring' && !m.copy);

/** `held` is the upload that is open on this device: its files need not be picked again, and it is finished before another.
 * `readOnly` is the auditor's first screen: every move and its report, and no buttons that change anything. */
export function MovesScreen({ readOnly, sending, held, go }: { readOnly?: boolean; sending: string | null; held: string | null; go: (r: Route) => void }) {
  const [rows, setRows] = useState<MoveRow[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [report, setReport] = useState<{ id: string; r: Report } | null>(null);
  const timer = useRef<ReturnType<typeof setInterval> | null>(null);

  const load = useCallback(async () => {
    try { setRows(await listMoves()); setError(null); } catch (e) { setError(msg(e)); }
  }, []);
  useEffect(() => { void load(); return () => { if (timer.current) clearInterval(timer.current); }; }, [load]);
  // While anything is copying, look again every few seconds.
  const anyLive = rows?.some((m) => stateOf(m, sending).live) ?? false;
  useEffect(() => {
    if (timer.current) clearInterval(timer.current);
    timer.current = anyLive ? setInterval(() => { void load(); }, 3000) : null;
    return () => { if (timer.current) clearInterval(timer.current); };
  }, [anyLive, load]);

  async function act(id: string, fn: () => Promise<unknown>) {
    setBusy(id); setError(null);
    try { await fn(); await load(); } catch (e) { setError(msg(e)); } finally { setBusy(null); }
  }

  return (
    <View style={{ gap: 16 }}>
      <H1>{readOnly ? 'Moves in this workspace' : 'Moves'}</H1>
      <Body muted>{readOnly ? 'You can read every move and its report. Changing something needs another role.' : 'Copies that run on the server carry on when the app is closed. Come back here to check them, stop them or continue them.'}</Body>
      <ErrorText message={error} />
      {!rows && !error && <Loading />}
      {rows?.length === 0 && (readOnly
        ? <Empty title="No moves yet" text="Moves show here as soon as someone plans one." />
        : <Empty title="No moves yet" text="Pick an account, check it, and plan your first move." action="Go to cloud accounts" onPress={() => go({ name: 'accounts' })} />)}
      {rows?.map((m) => {
        const s = stateOf(m, sending);
        const done = m.status === 'completed' || m.status === 'completed_with_errors';
        return (
          <Card key={m.id}>
            <Row left={<H2>{label(m.from)} to {label(m.to)}</H2>} right={<Tag tone={s.tone} label={s.short} />} />
            <Body muted style={{ fontSize: 13 }}>{m.created_at ? new Date(m.created_at).toLocaleString() : ''}</Body>
            <Bar label={s.text} detail={`${count(m.files.verified)} of ${count(m.files.verified + m.files.pending + m.files.failed)} files · ${bytes(m.bytes.verified)}`} pct={m.percent} color={m.files.failed ? colors.danger : colors.primary} />
            {m.files.failed > 0 && <Body style={{ color: colors.danger }}>{count(m.files.failed)} files failed</Body>}
            <ErrorText message={m.copy?.error ?? null} />
            {!readOnly && s.live && m.copy && m.copy.status !== 'cancelling' && m.id !== sending && <Button kind="secondary" label="Stop copying" onPress={() => act(m.id, () => cancelBackground(m.id))} busy={busy === m.id} />}
            {!readOnly && s.stopped && <Button label="Continue" onPress={() => act(m.id, () => continueBackground(m.id))} busy={busy === m.id} />}
            {!!m.needs_approval && m.status === 'planned' && <Body muted style={{ fontSize: 13 }}>{m.needs_approval === 1 ? '1 file looks sensitive' : `${count(m.needs_approval)} files look sensitive`}, so an owner or admin has to approve this plan.</Body>}
            {!readOnly && waits(m) && m.id !== sending && (!m.uploading || m.id === held) && (m.from_device
              ? held === m.id ? <Button label="Go to this upload" onPress={() => go({ name: 'upload' })} />
                : held ? <Body muted style={{ fontSize: 13 }}>Finish the upload that is open on this device first. Then you can go on with this one.</Body>
                  : <Button label={m.status === 'transferring' ? 'Continue the upload' : 'Review the plan'} onPress={() => go({ name: 'upload', id: m.id })} />
              : (m.from !== 'device') && <Button label={m.status === 'transferring' ? 'Start the copy' : 'Review the plan'} onPress={() => go({ name: 'plan', id: m.id })} />)}
            {done && <Button kind="secondary" label={report?.id === m.id ? 'Hide the report' : 'Show the report'} onPress={() => (report?.id === m.id ? setReport(null) : act(m.id, async () => setReport({ id: m.id, r: await readReport(m.id) })))} busy={busy === m.id} />}
            {report?.id === m.id && (
              <>
                <Fact name="Verified" value={`${count(report.r.totals.verified?.files ?? 0)} · ${bytes(report.r.totals.verified?.bytes ?? 0)}`} />
                <Fact name="Skipped" value={`${count(report.r.totals.skip?.files ?? 0)}`} />
                <Fact name="Failed" value={`${count(report.r.totals.failed?.files ?? 0)}`} />
                <Fact name="Audit log chain" value={`${report.r.audit.ok ? 'Intact' : 'Check needed'}`} />
                <LeftBehindCard jobId={m.id} />
                {report.r.failed_files.slice(0, 5).map((f) => <Body key={f.path} muted style={{ fontSize: 13 }}>{f.path}: {f.reason}</Body>)}
              </>
            )}
          </Card>
        );
      })}
      {!!rows?.length && <TextButton label="Refresh" onPress={load} />}
    </View>
  );
}
