import { useEffect, useRef, useState } from 'react';
import { View } from 'react-native';
import {
  BgRun, Connection, Layout, LeftOut, Plan, Progress, Report, analyzeJob, approveJob, backgroundStatus, cancelBackground, createMoveJob, jobProgress, listConnections,
  needsHashing, previewLayout, readReport, saveLayout, scanJob, startBackground, startJob,
} from '../api';
import { bytes, count, providerName } from '../format';
import { LeftBehindCard } from '../LeftBehindCard';
import { colors } from '../theme';
import { Bar, Body, Button, Card, Chip, ErrorText, H1, Row } from '../ui';

const stoppedWord = (b: BgRun | null) => (b?.status === 'cancelled' ? 'Stopped' : b?.status === 'failed' ? 'The copy stopped' : b?.status === 'interrupted' ? 'The copy was interrupted' : null);

const LAYOUTS: { id: Layout; label: string; hint: string }[] = [
  { id: 'keep', label: 'Keep my folders', hint: 'Same folders as the source.' },
  { id: 'by_type', label: 'By file type', hint: 'Documents, Photos, Videos and so on.' },
  { id: 'by_type_year', label: 'By type and year', hint: 'Documents / 2024 / file.pdf' },
];
const IDLE = [{ label: 'Move everything', days: 0 }, { label: 'Skip unused 1 year', days: 365 }, { label: 'Skip unused 2 years', days: 730 }];

type Stage = 'setup' | 'preparing' | 'plan' | 'moving' | 'done';
const msg = (e: unknown) => (e instanceof Error ? e.message : 'Something went wrong');

function LeftOutCard({ rows }: { rows: LeftOut[] }) {
  if (rows.length === 0) return null;
  return (
    <Card>
      <Body style={{ fontWeight: '700' }}>Cannot be moved</Body>
      {rows.map((r) => (
        <View key={r.reason} style={{ gap: 2 }}>
          <Row left={<Body muted>{r.reason}</Body>} right={<Body style={{ fontWeight: '700' }}>{count(r.files)}</Body>} />
          <Body muted style={{ fontSize: 13 }}>{r.examples.slice(0, 5).join(', ')}{r.files > Math.min(5, r.examples.length) ? ', and more' : ''}</Body>
        </View>
      ))}
      <Body muted style={{ fontSize: 13 }}>These stay in the source only. Keep it until you have dealt with them.</Body>
    </Card>
  );
}

export function MoveScreen({ source, onBack }: { source: Connection; onBack: () => void }) {
  const [stage, setStage] = useState<Stage>('setup');
  const [targets, setTargets] = useState<Connection[]>([]);
  const [target, setTarget] = useState<Connection | null>(null);
  const [layout, setLayout] = useState<Layout>('keep');
  const [idle, setIdle] = useState(0);
  const [jobId, setJobId] = useState<string | null>(null);
  const [plan, setPlan] = useState<Plan | null>(null);
  const [clashes, setClashes] = useState(0);
  const [leftOut, setLeftOut] = useState<LeftOut[]>([]);
  const [progress, setProgress] = useState<Progress | null>(null);
  const [bg, setBg] = useState<BgRun | null>(null);
  const [report, setReport] = useState<Report | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [exportGoogle, setExportGoogle] = useState(false);
  const polling = useRef<ReturnType<typeof setInterval> | null>(null);
  const stopPolling = () => { if (polling.current) clearInterval(polling.current); polling.current = null; };
  useEffect(() => stopPolling, []);

  useEffect(() => {
    listConnections()
      .then((all) => setTargets(all.filter((c) => c._id !== source._id && c.access === 'full' && c.status === 'connected')))
      .catch((e) => setError(msg(e)));
  }, [source._id]);

  async function prepare() {
    if (!target) return;
    setError(null); setStage('preparing');
    try {
      const { id } = await createMoveJob(source, target);
      setJobId(id);
      setLeftOut((await scanJob(id, source, exportGoogle)).left_out ?? []);
      const p = await analyzeJob(id, idle || null);
      const saved = await saveLayout(id, layout);   // the plan is not approved yet, so nothing moves
      setClashes(saved.renamed_to_avoid_clash);
      setPlan(p); setStage('plan');
    } catch (e) { setError(msg(e)); setStage('setup'); }
  }

  async function move() {
    if (!jobId || !target) return;
    setError(null); setBusy(true); setBg(null);
    try {
      await approveJob(jobId);          // refused when sensitive files need an admin: stay on the plan and say so
      setStage('moving');
      await startJob(jobId);
      await startCopy();
    } catch (e) { setError(msg(e)); }
    finally { setBusy(false); }
  }

  /** The server does the copying, so it carries on if this app is closed. We only start it and watch. */
  async function startCopy() {
    if (!jobId || !target) return;
    await startBackground(jobId, source, target, exportGoogle);
    watchInBackground();
  }

  /** Watching does not hold the buttons busy, so Stop stays available for the whole copy. */
  function watchInBackground() { watch().catch((e) => setError(msg(e))); }

  /** Polls every 2 seconds until the server says the copy is finished, stopped or failed. */
  function watch() {
    if (!jobId) return Promise.resolve();
    stopPolling();
    return new Promise<void>((resolve, reject) => {
      const tick = async () => {
        try {
          const [s, p] = await Promise.all([backgroundStatus(jobId), jobProgress(jobId)]);
          setBg(s); setProgress(p);
          if (s.status === 'done') { stopPolling(); setReport(await readReport(jobId)); setStage('done'); resolve(); }
          else if (s.status !== 'running' && s.status !== 'paused_quota' && s.status !== 'cancelling') { stopPolling(); resolve(); }
        } catch (e) { stopPolling(); reject(e); }
      };
      polling.current = setInterval(() => { void tick(); }, 2000);
      void tick();
    });
  }

  async function run(fn: () => Promise<void>) {
    setError(null); setBusy(true);
    try { await fn(); } catch (e) { setError(msg(e)); } finally { setBusy(false); }
  }

  const transfer = plan?.summary.transfer ?? { files: 0, bytes: 0 };
  const skipped = plan?.summary.skip ?? { files: 0, bytes: 0 };
  const blockedIssue = plan?.preflight.find((i) => i.blocking);

  return (
    <View style={{ gap: 16 }}>
      {stage !== 'moving' && <Button kind="secondary" label="Back" onPress={onBack} />}
      <H1>Move files</H1>
      <Body muted>From {providerName(source.provider)} {source.account ?? ''}. Your source files are never changed or deleted.</Body>
      <ErrorText message={error} />

      {stage === 'setup' && (
        <>
          <Card>
            <Body style={{ fontWeight: '700' }}>Move to</Body>
            {targets.length === 0 && <Body muted>This needs a second account that was connected with full access, so that files can be written into it.</Body>}
            <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: 8 }}>
              {targets.map((c) => <Chip key={c._id} label={`${providerName(c.provider)} ${c.account ?? ''}`} on={target?._id === c._id} onPress={() => setTarget(c)} />)}
            </View>
          </Card>
          <Card>
            <Body style={{ fontWeight: '700' }}>Folders at the destination</Body>
            {LAYOUTS.map((l) => (
              <View key={l.id} style={{ gap: 2 }}>
                <Chip label={l.label} on={layout === l.id} onPress={() => setLayout(l.id)} />
                {layout === l.id && <Body muted style={{ fontSize: 13 }}>{l.hint}</Body>}
              </View>
            ))}
          </Card>
          <Card>
            <Body style={{ fontWeight: '700' }}>Unused files</Body>
            <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: 8 }}>
              {IDLE.map((c) => <Chip key={c.days} label={c.label} on={idle === c.days} onPress={() => setIdle(c.days)} />)}
            </View>
            <Body muted style={{ fontSize: 13 }}>Exact duplicates and junk files are skipped by the default policy. You review the plan before anything moves.</Body>
          </Card>
          {source.provider === 'google_drive' && (
            <Card>
              <Body style={{ fontWeight: '700' }}>Google Docs, Sheets and Slides</Body>
              <Chip label="Also convert them to Word, Excel and PowerPoint" on={exportGoogle} onPress={() => setExportGoogle(!exportGoogle)} />
              <Body muted style={{ fontSize: 13 }}>Experimental. Google files are not real files, so they are skipped unless you turn this on. The converted copies are checked, and any that do not match are reported as failed. The originals stay untouched.</Body>
            </Card>
          )}
          {needsHashing(source.provider) && <Body muted style={{ fontSize: 13 }}>{providerName(source.provider)} gives no file checksums, so each file is read once to make one before the plan. Large sources take longer to plan.</Body>}
          <Button label="Build the plan" onPress={prepare} disabled={!target} />
        </>
      )}

      {stage === 'preparing' && <Body muted>Reading your files and building the plan. A large drive can take a few minutes. Nothing is copied yet.</Body>}

      {stage === 'plan' && plan && target && (
        <>
          <View style={{ backgroundColor: colors.ink, borderRadius: 18, padding: 20, gap: 4 }}>
            <Body style={{ color: colors.onInkMuted, fontSize: 13 }}>Ready to move to {providerName(target.provider)} {target.account ?? ''}</Body>
            <Body style={{ color: colors.white, fontSize: 32, lineHeight: 38, fontWeight: '700' }}>{bytes(transfer.bytes)}</Body>
            <Body style={{ color: colors.onInkMuted }}>{count(transfer.files)} files</Body>
          </View>
          <Card>
            <Row left={<Body muted>Will be skipped</Body>} right={<Body style={{ fontWeight: '700' }}>{count(skipped.files)} · {bytes(skipped.bytes)}</Body>} />
            <Row left={<Body muted>Skipped as unused</Body>} right={<Body style={{ fontWeight: '700' }}>{count(plan.summary.idle_skipped)}</Body>} />
            <Row left={<Body muted>Blocked by policy</Body>} right={<Body style={{ fontWeight: '700' }}>{count(plan.summary.block?.files ?? 0)}</Body>} />
            <Row left={<Body muted>Renamed to avoid a name clash</Body>} right={<Body style={{ fontWeight: '700' }}>{count(clashes)}</Body>} />
          </Card>
          {jobId && <LeftBehindCard jobId={jobId} />}
          <LeftOutCard rows={leftOut} />
          {plan.preflight.map((i) => <Body key={i.code} style={{ color: i.blocking ? colors.danger : colors.muted }}>{i.message}</Body>)}
          <Body muted style={{ fontSize: 13 }}>File contents pass through the Databunk server while they are copied. They are not stored there, and each file is checked by SHA-256 after it arrives.</Body>
          <Button label={`Approve and move ${count(transfer.files)} files`} onPress={move} busy={busy} disabled={!!blockedIssue || transfer.files === 0} />
        </>
      )}

      {stage === 'moving' && (
        <Card>
          <Body style={{ fontWeight: '700' }}>{bg?.status === 'paused_quota' ? 'Paused by the provider’s limits' : bg?.status === 'cancelling' ? 'Stopping…' : stoppedWord(bg) ?? 'Moving your files'}</Body>
          <Bar label="Verified" detail={`${count(progress?.verified.files ?? 0)} files · ${bytes(progress?.verified.bytes ?? 0)}`} pct={progress?.percent ?? 0} />
          <Body muted>{count(progress?.pending.files ?? 0)} left · {count(progress?.failed.files ?? 0)} failed</Body>
          {(bg?.status === 'running' || bg?.status === 'paused_quota') && (
            <>
              <Body muted>{bg.status === 'paused_quota' ? 'The cloud provider asked us to slow down. The copy resumes by itself. ' : ''}The copy runs on the Databunk server, so you can close this app. Come back to check it, or stop it here.</Body>
              <Button kind="secondary" label="Stop copying" onPress={() => run(async () => { await cancelBackground(jobId!); })} busy={busy} />
            </>
          )}
          {bg && ['failed', 'cancelled', 'interrupted'].includes(bg.status) && (
            <>
              {bg.error && <Body style={{ color: colors.danger }}>{bg.error}</Body>}
              <Body muted>{bg.status === 'interrupted' ? 'The server restarted. ' : ''}Files already verified stay verified. Continuing only copies what is left.</Body>
              <Button label="Continue" onPress={() => run(startCopy)} busy={busy} />
            </>
          )}
        </Card>
      )}

      {stage === 'done' && report && (
        <>
          <Card>
            <Body style={{ fontWeight: '700' }}>Finished</Body>
            <Row left={<Body muted>Verified at the destination</Body>} right={<Body style={{ fontWeight: '700' }}>{count(report.totals.verified?.files ?? 0)} · {bytes(report.totals.verified?.bytes ?? 0)}</Body>} />
            <Row left={<Body muted>Skipped</Body>} right={<Body style={{ fontWeight: '700' }}>{count(report.totals.skip?.files ?? 0)}</Body>} />
            <Row left={<Body muted>Failed</Body>} right={<Body style={{ fontWeight: '700' }}>{count(report.totals.failed?.files ?? 0)}</Body>} />
            <Row left={<Body muted>Files whose checksum differed</Body>} right={<Body style={{ fontWeight: '700' }}>{count(report.verification.hash_mismatches)}</Body>} />
            <Row left={<Body muted>Audit log chain</Body>} right={<Body style={{ fontWeight: '700' }}>{report.audit.ok ? 'Intact' : 'Check needed'}</Body>} />
          </Card>
          {report.failed_files.length > 0 && (
            <Card>
              <Body style={{ fontWeight: '700' }}>Files that did not copy</Body>
              {report.failed_files.slice(0, 10).map((f) => <Row key={f.path} left={<><Body style={{ fontWeight: '600' }}>{f.path}</Body><Body muted style={{ fontSize: 13 }}>{f.reason}</Body></>} />)}
            </Card>
          )}
          {jobId && <LeftBehindCard jobId={jobId} />}
          <LeftOutCard rows={report.left_out ?? []} />
          {report.recommendations.length > 0 && (
            <Card>
              <Body style={{ fontWeight: '700' }}>What to do next</Body>
              {report.recommendations.map((r) => <Body key={r} muted>{r}</Body>)}
            </Card>
          )}
          <Body muted style={{ fontSize: 13 }}>Your source files are untouched. Check the destination before you remove anything from the source.</Body>
          <Button label="Done" onPress={onBack} />
        </>
      )}
    </View>
  );
}
