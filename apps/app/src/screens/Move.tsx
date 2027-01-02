import { useEffect, useRef, useState } from 'react';
import { View } from 'react-native';
import {
  BgRun, Connection, Job, Layout, LeftOut, Plan, Progress, Report, analyzeJob, approveJob, backgroundStatus, cancelBackground, createMoveJob, jobProgress, listConnections,
  needsHashing, previewLayout, readJob, readReport, saveLayout, scanJob, startBackground, startJob,
} from '../api';
import { bytes, count, providerName } from '../format';
import { LeftBehindCard } from '../LeftBehindCard';
import { ApprovalNote } from '../ApprovalNote';
import { Route } from '../router';
import { Bar, Body, Button, Card, Columns, ErrorText, Fact, H1, H2, Headline, Loading, Note, Option, Row, Steps, TextButton } from '../ui';

const stoppedWord = (b: BgRun | null) => (b?.status === 'cancelled' ? 'Stopped' : b?.status === 'failed' ? 'The copy stopped' : b?.status === 'interrupted' ? 'The copy was interrupted' : null);

const LAYOUTS: { id: Layout; label: string; hint: string }[] = [
  { id: 'keep', label: 'Keep my folders', hint: 'Same folders as the source.' },
  { id: 'by_type', label: 'By file type', hint: 'Documents, Photos, Videos and so on.' },
  { id: 'by_type_year', label: 'By type and year', hint: 'Documents / 2024 / file.pdf' },
];
const IDLE = [{ label: 'Move everything', days: 0 }, { label: 'Skip files not used for 1 year', days: 365 }, { label: 'Skip files not used for 2 years', days: 730 }];

type Stage = 'setup' | 'preparing' | 'plan' | 'moving' | 'done';
const msg = (e: unknown) => (e instanceof Error ? e.message : 'Something went wrong');

function LeftOutCard({ rows }: { rows: LeftOut[] }) {
  if (rows.length === 0) return null;
  return (
    <Card>
      <H2>Cannot be moved</H2>
      {rows.map((r) => (
        <View key={r.reason} style={{ gap: 2 }}>
          <Fact name={r.reason} value={`${count(r.files)}`} />
          <Body muted style={{ fontSize: 13 }}>{r.examples.slice(0, 5).join(', ')}{r.files > Math.min(5, r.examples.length) ? ', and more' : ''}</Body>
        </View>
      ))}
      <Body muted style={{ fontSize: 13 }}>These stay in the source only. Keep it until you have dealt with them.</Body>
    </Card>
  );
}

/** Opens a plan that was made earlier, here or on another device. A move that is already copying or finished is shown under Moves. */
export function PlanScreen({ id, admin, go }: { id: string; admin: boolean; go: (r: Route) => void }) {
  const [saved, setSaved] = useState<{ job: Job; source: Connection; target: Connection } | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    Promise.all([readJob(id), listConnections(), backgroundStatus(id)]).then(([job, all, run]) => {
      if (job.source_type !== 'cloud' || !['planned', 'approved', 'transferring'].includes(job.status) || run.status !== 'none') return setError('This move has no plan waiting. Look under Moves to see how it went.');
      const source = all.find((c) => c._id === job.source_connection_id);
      const target = all.find((c) => c._id === job.target_connection_id);
      if (!source || !target) return setError(job.source_connection_id && job.target_connection_id ? 'An account this plan was made for is not connected any more. Plan the move again.' : 'This move was planned before Databunk kept plans, so it cannot go on. Plan it again.');
      setSaved({ job, source, target });
    }).catch((e) => setError(msg(e)));
  }, [id]);
  if (error) return <View style={{ gap: 16 }}><ErrorText message={error} /><Button label="Go to moves" onPress={() => go({ name: 'moves' })} /></View>;
  return saved ? <MoveScreen source={saved.source} saved={saved} admin={admin} go={go} /> : <Loading />;
}

export function MoveScreen({ source, saved, admin, go }: { source: Connection; saved?: { job: Job; target: Connection }; admin: boolean; go: (r: Route) => void }) {
  const old = saved?.job;
  const [stage, setStage] = useState<Stage>(old ? 'plan' : 'setup');
  const [targets, setTargets] = useState<Connection[] | null>(null);
  const [target, setTarget] = useState<Connection | null>(saved?.target ?? null);
  const [layout, setLayout] = useState<Layout>('keep');
  const [idle, setIdle] = useState(0);
  const [jobId, setJobId] = useState<string | null>(old?.id ?? null);
  const [plan, setPlan] = useState<Plan | null>(old ? { status: old.status, summary: old.totals, preflight: old.preflight } : null);
  const [clashes, setClashes] = useState(old?.renamed_to_avoid_clash ?? 0);
  const [leftOut, setLeftOut] = useState<LeftOut[]>(old?.left_out ?? []);
  const [progress, setProgress] = useState<Progress | null>(null);
  const [bg, setBg] = useState<BgRun | null>(null);
  const [report, setReport] = useState<Report | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [exportGoogle, setExportGoogle] = useState(old?.export_google_native ?? false);
  const polling = useRef<ReturnType<typeof setInterval> | null>(null);
  const stopPolling = () => { if (polling.current) clearInterval(polling.current); polling.current = null; };
  useEffect(() => stopPolling, []);

  useEffect(() => {
    listConnections()
      .then((all) => {
        const fit = all.filter((c) => c._id !== source._id && c.access === 'full' && c.status === 'connected');
        setTargets(fit);
        if (fit.length === 1) setTarget((t) => t ?? fit[0]);
      })
      .catch((e) => { setTargets([]); setError(msg(e)); });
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
      // Someone else may have gone further with this plan since it was opened, or an earlier try stopped halfway.
      let { status } = await readJob(jobId);
      if (status === 'planned') status = (await approveJob(jobId)).status;          // refused when sensitive files need an admin: stay on the plan and say so
      if (status === 'approved') await startJob(jobId);
      await startCopy();
      setStage('moving');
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
  const sensitive = plan?.summary.pending_approval ?? { files: 0, bytes: 0 };
  const needsAdmin = sensitive.files > 0 && plan?.status === 'planned';
  const all = { files: transfer.files + sensitive.files, bytes: transfer.bytes + sensitive.bytes };
  const blockedIssue = plan?.preflight.find((i) => i.blocking);

  return (
    <View style={{ gap: 16 }}>
      <TextButton icon="back" label={saved ? 'Moves' : 'Cloud accounts'} onPress={() => go({ name: saved ? 'moves' : 'accounts' })} />
      <H1>Move files</H1>
      <Body muted>From {providerName(source.provider)} {source.account ?? ''}. Your source files are never changed or deleted.</Body>
      <Steps names={['Choose', 'Review', 'Copy', 'Done']} at={{ setup: 0, preparing: 0, plan: 1, moving: 2, done: 4 }[stage]} />
      <ErrorText message={error} />

      {stage === 'setup' && (
        <>
          <Columns>
          <Card>
            <H2>Move to</H2>
            {!targets && <Loading />}
            {targets?.length === 0 && (
              <>
                <Body muted>Files need a second account to go to, connected with “Read and write”. There is none yet.</Body>
                <Button kind="secondary" label="Go to cloud accounts" onPress={() => go({ name: 'accounts' })} />
              </>
            )}
            {targets?.map((c) => <Option key={c._id} title={c.account ?? providerName(c.provider)} hint={providerName(c.provider)} on={target?._id === c._id} onPress={() => setTarget(c)} />)}
          </Card>
          <Card>
            <H2>Folders at the destination</H2>
            {LAYOUTS.map((l) => <Option key={l.id} title={l.label} hint={l.hint} on={layout === l.id} onPress={() => setLayout(l.id)} />)}
          </Card>
          <Card>
            <H2>Unused files</H2>
            {IDLE.map((c) => <Option key={c.days} title={c.label} on={idle === c.days} onPress={() => setIdle(c.days)} />)}
            <Body muted style={{ fontSize: 13 }}>Exact duplicates and junk files are skipped by the default policy. You review the plan before anything moves.</Body>
          </Card>
          {source.provider === 'google_drive' && (
            <Card>
              <H2>Google Docs, Sheets and Slides</H2>
              <Option multiple title="Also convert them to Word, Excel and PowerPoint" on={exportGoogle} onPress={() => setExportGoogle(!exportGoogle)} />
              <Body muted style={{ fontSize: 13 }}>Experimental. Google files are not real files, so they are skipped unless you turn this on. The converted copies are checked, and any that do not match are reported as failed. The originals stay untouched.</Body>
            </Card>
          )}
          </Columns>
          {needsHashing(source.provider) && <Body muted style={{ fontSize: 13 }}>{providerName(source.provider)} gives no file checksums, so each file is read once to make one before the plan. Large sources take longer to plan.</Body>}
          <Button label="Build the plan" onPress={prepare} disabled={!target} />
        </>
      )}

      {stage === 'preparing' && <Card><H2>Building the plan</H2><Loading text="Reading your files. A large drive can take a few minutes, so keep this screen open. Nothing is copied yet." /></Card>}

      {stage === 'plan' && plan && target && (
        <>
          <Headline over={`Ready to move to ${providerName(target.provider)} ${target.account ?? ''}`} value={bytes(all.bytes)} under={`${count(all.files)} files`} />
          <Card>
            <Fact name="Will be skipped" value={`${count(skipped.files)} · ${bytes(skipped.bytes)}`} />
            <Fact name="Skipped as unused" value={`${count(plan.summary.idle_skipped)}`} />
            <Fact name="Blocked by policy" value={`${count(plan.summary.block?.files ?? 0)}`} />
            <Fact name="Renamed to avoid a name clash" value={`${count(clashes)}`} />
          </Card>
          {needsAdmin && <ApprovalNote files={sensitive.files} admin={admin} />}
          {jobId && <LeftBehindCard jobId={jobId} />}
          <LeftOutCard rows={leftOut} />
          {plan.preflight.map((i) => <Note key={i.code} tone={i.blocking ? 'bad' : 'info'}>{i.message}</Note>)}
          <Body muted style={{ fontSize: 13 }}>File contents pass through the Databunk server while they are copied. They are not stored there, and each file is checked by SHA-256 after it arrives.</Body>
          <Button label={`Approve and move ${count(all.files)} files`} onPress={move} busy={busy} disabled={!!blockedIssue || all.files === 0 || (needsAdmin && !admin)} />
          <Button kind="secondary" label="Change my choices" onPress={() => { setError(null); setStage('setup'); }} disabled={busy} />
        </>
      )}

      {stage === 'moving' && (
        <Card>
          <Body style={{ fontWeight: '700' }}>{bg?.status === 'paused_quota' ? 'Paused by the provider’s limits' : bg?.status === 'cancelling' ? 'Stopping…' : stoppedWord(bg) ?? 'Moving your files'}</Body>
          <Bar label="Verified" detail={`${count(progress?.verified.files ?? 0)} files · ${bytes(progress?.verified.bytes ?? 0)}`} pct={progress?.percent ?? 0} />
          <Body muted>{count(progress?.pending.files ?? 0)} left · {count(progress?.failed.files ?? 0)} failed</Body>
          {(bg?.status === 'running' || bg?.status === 'paused_quota') && (
            <>
              <Body muted>{bg.status === 'paused_quota' ? 'The cloud provider asked us to slow down. The copy resumes by itself. ' : ''}The copy runs on the Databunk server, so you can close this page. Find it again under Moves, or stop it here.</Body>
              <Button kind="secondary" label="Stop copying" onPress={() => run(async () => { await cancelBackground(jobId!); })} busy={busy} />
            </>
          )}
          {bg && ['failed', 'cancelled', 'interrupted'].includes(bg.status) && (
            <>
              <ErrorText message={bg.error ?? null} />
              <Body muted>{bg.status === 'interrupted' ? 'The server restarted. ' : ''}Files already verified stay verified. Continuing only copies what is left.</Body>
              <Button label="Continue" onPress={() => run(startCopy)} busy={busy} />
            </>
          )}
        </Card>
      )}

      {stage === 'done' && report && (
        <>
          <Card>
            <H2>Finished</H2>
            <Fact name="Verified at the destination" value={`${count(report.totals.verified?.files ?? 0)} · ${bytes(report.totals.verified?.bytes ?? 0)}`} />
            <Fact name="Skipped" value={`${count(report.totals.skip?.files ?? 0)}`} />
            <Fact name="Failed" value={`${count(report.totals.failed?.files ?? 0)}`} />
            <Fact name="Files whose checksum differed" value={`${count(report.verification.hash_mismatches)}`} />
            <Fact name="Audit log chain" value={`${report.audit.ok ? 'Intact' : 'Check needed'}`} />
          </Card>
          {report.failed_files.length > 0 && (
            <Card>
              <H2>Files that did not copy</H2>
              {report.failed_files.slice(0, 10).map((f) => <Row key={f.path} left={<><Body style={{ fontWeight: '600' }}>{f.path}</Body><Body muted style={{ fontSize: 13 }}>{f.reason}</Body></>} />)}
            </Card>
          )}
          {jobId && <LeftBehindCard jobId={jobId} />}
          <LeftOutCard rows={report.left_out ?? []} />
          {report.recommendations.length > 0 && (
            <Card>
              <H2>What to do next</H2>
              {report.recommendations.map((r) => <Body key={r} muted>{r}</Body>)}
            </Card>
          )}
          <Body muted style={{ fontSize: 13 }}>Your source files are untouched. Check the destination before you remove anything from the source.</Body>
          <Button label="See all moves" onPress={() => go({ name: 'moves' })} />
        </>
      )}
    </View>
  );
}
