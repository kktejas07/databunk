import { useEffect, useRef, useState } from 'react';
import { Platform, View } from 'react-native';
import {
  ApiError, CHUNK_SIZE, Connection, Job, Layout, ManifestFile, Plan, Progress, Report, analyzeJob, approveJob, beginLocalUpload, createLocalJob, filesToSend,
  finishLocalFile, giveUpUpload, jobProgress, listConnections, finishJob, readJob, readReport, releaseUpload, ResumeFile, saveLayout, sendChunk, sendManifest, startJob,
} from '../api';
import { bytes, count, providerName } from '../format';
import { getRandomBytes } from 'expo-crypto';
import { LocalFile, hashFile, pickFiles } from '../localFiles';
import { LeftBehindCard } from '../LeftBehindCard';
import { ApprovalNote } from '../ApprovalNote';
import { Route } from '../router';
import { Bar, Body, Button, Card, Columns, Confirm, ErrorText, Fact, H1, H2, Headline, Loading, Note, Option, Row, Steps } from '../ui';

const LAYOUTS: { id: Layout; label: string; hint: string }[] = [
  { id: 'keep', label: 'Keep my folders', hint: 'Same folders as on this device.' },
  { id: 'by_type', label: 'By file type', hint: 'Documents, Photos, Videos and so on.' },
  { id: 'by_type_year', label: 'By type and year', hint: 'Documents / 2024 / file.pdf' },
];

type Stage = 'setup' | 'again' | 'preparing' | 'plan' | 'sending' | 'done';
const msg = (e: unknown) => (e instanceof Error ? e.message : 'Something went wrong');
const wait = (ms: number) => new Promise((r) => setTimeout(r, ms));

const files1 = (n: number) => (n === 1 ? '1 file' : `${count(n)} files`);

function Names({ files }: { files: ResumeFile[] }) {
  return <Body muted style={{ fontSize: 13 }}>{files.slice(0, 5).map((f) => f.path).join(', ')}{files.length > 5 ? ` and ${count(files.length - 5)} more` : ''}</Body>;
}

/** Sends one file. A chunk is tried three times. If the server lost its place (a restart), the file starts again from the beginning. */
async function sendFile(jobId: string, fileId: string, f: LocalFile, chunks: number, w: string, stopped: () => boolean, onBytes: (n: number) => void): Promise<'verified' | 'failed' | 'stopped'> {
  for (let round = 0; round < 3; round++) {
    let restart = false;
    for (let i = 0; i < chunks && !restart; i++) {
      if (stopped()) return 'stopped';
      const data = await f.read(i * CHUNK_SIZE, Math.min(CHUNK_SIZE, f.size - i * CHUNK_SIZE));
      for (let attempt = 0; ; attempt++) {
        try {
          const r = await sendChunk(jobId, fileId, i, data, w);
          onBytes(data.length);
          if (r.state) return r.state;             // it had arrived in an earlier try
          break;
        }
        catch (e) {
          if (e instanceof ApiError && e.status === 409) { restart = true; break; }
          if (attempt >= 3 || (e instanceof ApiError && e.status === 423)) throw e;      // 423: another window sends this upload now
          await wait(e instanceof ApiError && e.status === 429 ? 30000 : 1000 * 2 ** attempt);
        }
      }
    }
    if (restart) continue;
    const r = await finishLocalFile(jobId, fileId, w);
    if (r.state !== 'retry') return r.state;
  }
  return 'failed';
}

/** `onState` tells the menu how far an upload is and which job it is, and null when there is nothing to lose by leaving.
 * `resume` is the job of an earlier upload to go on with. Its files have to be picked again, because a browser may not reopen them by itself. */
export function UploadScreen({ resume, admin, onState, onSending, onFresh, go }: { resume: string | null; admin: boolean; onState: (s: string | null, jobId: string | null) => void; onSending: (jobId: string | null) => void; onFresh: () => void; go: (r: Route) => void }) {
  const [stage, setStage] = useState<Stage>(resume ? 'again' : 'setup');
  const [targets, setTargets] = useState<Connection[] | null>(null);
  const [target, setTarget] = useState<Connection | null>(null);
  const [layout, setLayout] = useState<Layout>('keep');
  const [files, setFiles] = useState<LocalFile[]>([]);
  const [jobId, setJobId] = useState<string | null>(resume);
  const [job, setJob] = useState<Job | null>(null);                 // the earlier upload, when going on with one
  const [rest, setRest] = useState<ResumeFile[]>([]);               // its files that have not arrived
  const [missing, setMissing] = useState<ResumeFile[]>([]);         // those of them that are not among the picked files
  const [plan, setPlan] = useState<Plan | null>(null);
  const [hashed, setHashed] = useState(0);
  const [sentBytes, setSentBytes] = useState(0);
  const [progress, setProgress] = useState<Progress | null>(null);
  const [report, setReport] = useState<Report | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [paused, setPaused] = useState(false);
  const stop = useRef(false);
  const [me] = useState(() => Array.from(getRandomBytes(16), (b) => b.toString(16).padStart(2, '0')).join(''));      // this window's name for the server
  const bySha = useRef(new Map<string, LocalFile>());               // found by content, so a renamed or moved file is still found and a changed one is not sent
  const total = files.reduce((n, f) => n + f.size, 0);

  useEffect(() => {
    listConnections().then(async (all) => {
      if (resume) {
        const [j, left] = await Promise.all([readJob(resume), filesToSend(resume)]);
        const toId = j.target_connection_id ?? j.local_connection_id;          // uploads from before plans kept their destination have only the second
        const to = all.find((c) => c._id === toId);
        if (j.source_type !== 'local' || !['planned', 'approved', 'transferring'].includes(j.status)) throw new Error('This upload is already finished. Its report is under Moves.');
        setRest(left); setJob(j);
        if (!to) throw new Error(toId ? 'The account these files were going to is not connected any more. Start a new upload for what is missing.' : 'This upload was planned before Databunk kept plans, so it cannot go on. Start a new upload.');
        setTarget(to);
        setPlan({ status: j.status, summary: j.totals, preflight: j.preflight });
        setProgress(await jobProgress(resume));
        return;
      }
      const fit = all.filter((c) => c.access === 'full' && c.status === 'connected');
      setTargets(fit);
      if (fit.length === 1) setTarget(fit[0]);
    }).catch((e) => { setTargets([]); setError(msg(e)); });
    return () => { stop.current = true; };
  }, [resume]);

  const state = stage === 'setup' || stage === 'again' ? null : stage === 'sending' ? (paused ? 'paused' : `${progress?.percent ?? 0}%`) : stage === 'done' ? 'done' : stage === 'preparing' ? 'checking' : 'ready';
  useEffect(() => { onState(state, state ? jobId : null); }, [state, jobId, onState]);
  const sending = stage === 'sending' && !paused ? jobId : null;
  useEffect(() => { onSending(sending); }, [sending, onSending]);
  useEffect(() => () => onSending(null), [onSending]);
  useEffect(() => {
    if (Platform.OS !== 'web' || !sending) return;
    const leave = () => { void releaseUpload(sending, me); };
    window.addEventListener('pagehide', leave);
    return () => window.removeEventListener('pagehide', leave);
  }, [sending, me]);
  // Closing the tab would stop these, so the browser asks first.
  const atRisk = stage === 'preparing' || (stage === 'sending' && !paused);
  useEffect(() => {
    if (Platform.OS !== 'web' || !atRisk) return;
    const ask = (e: BeforeUnloadEvent) => { e.preventDefault(); };
    window.addEventListener('beforeunload', ask);
    return () => window.removeEventListener('beforeunload', ask);
  }, [atRisk]);

  async function choose(folder: boolean) {
    setError(null);
    try {
      const picked = await pickFiles(folder);
      if (!picked.length) return;
      if (stage === 'setup') setFiles(picked); else await findAgain(picked);
    } catch (e) { setError(msg(e)); }
  }

  /** Going on with an upload: checks which of the picked files are the ones still to send. Several picks add up. */
  async function findAgain(picked: LocalFile[]) {
    const before = stage;
    const sizes = new Set(rest.map((f) => f.size));
    const maybe = picked.filter((f) => sizes.has(f.size));
    setFiles(maybe); setHashed(0); setStage('preparing');
    try {
      for (const f of maybe) bySha.current.set(await hashFile(f, (n) => setHashed((h) => h + n)), f);
      const gone = rest.filter((f) => !bySha.current.has(f.sha256));
      setMissing(gone);
      if (gone.length === rest.length) { setError('None of these are the files this upload is waiting for. A file that was changed since then counts as another file.'); setStage(before); return; }
      setStage('plan');
    } catch (e) { setError(msg(e)); setStage(before); }
  }

  async function prepare() {
    if (!target || !files.length) return;
    setError(null); setStage('preparing'); setHashed(0);
    bySha.current.clear(); setMissing([]);
    try {
      const { id } = await createLocalJob(target);
      setJobId(id);
      const manifest: ManifestFile[] = [];
      for (const f of files) {
        const sha256 = await hashFile(f, (n) => setHashed((h) => h + n));
        bySha.current.set(sha256, f);
        manifest.push({ path: f.path, size: f.size, sha256, mime: f.mime, modified_at: f.modifiedAt });
      }
      for (let i = 0; i < manifest.length; i += 2000) await sendManifest(id, manifest.slice(i, i + 2000), i + 2000 >= manifest.length);
      const p = await analyzeJob(id, null);
      await saveLayout(id, layout);
      setPlan(p); setStage('plan');
    } catch (e) { setError(msg(e)); setStage('setup'); }
  }

  async function upload() {
    if (!jobId || !target) return;
    setError(null); setBusy(true); setPaused(false); stop.current = false;
    try {
      // The plan may have been approved already: by an admin, or in an earlier try that stopped halfway.
      let { status } = await readJob(jobId);
      if (status === 'planned') status = (await approveJob(jobId)).status;
      if (status === 'approved') await startJob(jobId);
      setPlan((p) => p && { ...p, status: 'transferring' });
      setJob((j) => j && { ...j, status: 'transferring' });
      setStage('sending');
      await beginLocalUpload(jobId, target, me);
      for (const rf of await filesToSend(jobId)) {
        const f = bySha.current.get(rf.sha256);
        if (!f) continue;
        const r = await sendFile(jobId, rf.file_id, f, rf.chunk_count, me, () => stop.current, (n) => setSentBytes((b) => b + n));
        setProgress(await jobProgress(jobId));
        if (r === 'stopped') { setPaused(true); return; }
      }
      const left = await filesToSend(jobId);
      if (left.length) { setRest(left); setMissing(left.filter((f) => !bySha.current.has(f.sha256))); setPaused(true); return; }
      await finish(jobId);
    } catch (e) { setError(msg(e)); setPaused(true); }
    finally { void releaseUpload(jobId, me); setBusy(false); bySha.current.forEach((f) => f.close()); }
  }

  async function finish(id: string) {
    await finishJob(id);
    setReport(await readReport(id));
    setMissing([]); setPaused(false); setStage('done');
  }

  async function giveUp() {
    if (!jobId) return;
    setError(null); setBusy(true);
    try { await giveUpUpload(jobId, me); await finish(jobId); } catch (e) { setError(msg(e)); } finally { void releaseUpload(jobId, me); setBusy(false); }
  }

  const transfer = plan?.summary.transfer ?? { files: 0, bytes: 0 };
  const skipped = plan?.summary.skip ?? { files: 0, bytes: 0 };
  const sensitive = plan?.status === 'planned' ? plan.summary.pending_approval ?? { files: 0, bytes: 0 } : { files: 0, bytes: 0 };
  const sum = (list: ResumeFile[]) => ({ files: list.length, bytes: list.reduce((n, f) => n + f.size, 0) });
  const left = sum(rest), gone = sum(missing);
  const toSend = job ? { files: left.files - gone.files, bytes: left.bytes - gone.bytes } : { files: transfer.files + sensitive.files, bytes: transfer.bytes + sensitive.bytes };
  const started = job?.status === 'transferring';
  const picker = (
    <View style={{ gap: 12 }}>
      <Button label="Pick files" onPress={() => choose(false)} disabled={busy} />
      {Platform.OS === 'web' && <Button kind="secondary" label="Pick a folder" onPress={() => choose(true)} disabled={busy} />}
    </View>
  );
  const blockedIssue = plan?.preflight.find((i) => i.blocking);

  return (
    <View style={{ gap: 16 }}>
      <H1>{resume ? 'Continue an upload' : 'Upload files'}</H1>
      <Body muted>Files are read on this {Platform.OS === 'web' ? 'computer' : 'phone'} and a checksum is made for each one before anything is sent. Nothing on this device is changed or deleted.</Body>
      <Steps names={['Choose', 'Review', 'Upload', 'Done']} at={{ setup: 0, again: 0, preparing: 0, plan: 1, sending: 2, done: 4 }[stage]} />
      <ErrorText message={error} />

      {stage === 'setup' && (
        <>
          <Columns>
          <Card>
            <H2>Upload to</H2>
            {!targets && <Loading />}
            {targets?.length === 0 && (
              <>
                <Body muted>This needs an account connected with “Read and write”, so that files can be put into it. There is none yet.</Body>
                <Button kind="secondary" label="Go to cloud accounts" onPress={() => go({ name: 'accounts' })} />
              </>
            )}
            {targets?.map((c) => <Option key={c._id} title={c.account ?? providerName(c.provider)} hint={providerName(c.provider)} on={target?._id === c._id} onPress={() => setTarget(c)} />)}
          </Card>
          <Card>
            <H2>Files</H2>
            <Body muted>{files.length ? `${count(files.length)} files · ${bytes(total)} picked` : 'Nothing picked yet.'}</Body>
            <Button kind="secondary" label="Pick files" onPress={() => choose(false)} />
            {Platform.OS === 'web' && <Button kind="secondary" label="Pick a folder" onPress={() => choose(true)} />}
          </Card>
          <Card>
            <H2>Folders at the destination</H2>
            {LAYOUTS.map((l) => <Option key={l.id} title={l.label} hint={l.hint} on={layout === l.id} onPress={() => setLayout(l.id)} />)}
          </Card>
          </Columns>
          <Button label="Build the plan" onPress={prepare} disabled={!target || files.length === 0} />
        </>
      )}

      {stage === 'again' && !job && !error && <Loading />}
      {stage === 'again' && !target && !!error && (
        <>
          <Button label="Go to moves" onPress={() => go({ name: 'moves' })} />
          {started && <Confirm label="End this upload" question={`${files1(left.files)} will be listed as not uploaded. What has arrived stays.`} yes="End it" onYes={giveUp} busy={busy} />}
        </>
      )}
      {stage === 'again' && job && target && (
        <>
          <Headline over={`Still to go to ${providerName(target.provider)} ${target.account ?? ''}`} value={bytes(left.bytes)} under={files1(left.files)} />
          {started && (progress?.verified.files ?? 0) > 0 && <Body muted>{files1(progress!.verified.files)} already arrived and {progress!.verified.files === 1 ? 'is' : 'are'} not sent again.</Body>}
          <Card>
            <H2>Pick the files again</H2>
            <Body muted>{Platform.OS === 'web' ? 'A browser cannot open your files again by itself.' : 'The app cannot open your files again by itself.'} Pick the same files or folder. It does not matter if you pick more: only the ones still missing are sent.</Body>
            <Names files={rest} />
            {picker}
          </Card>
          {started && <Confirm label="Finish without these files" question={`${files1(left.files)} will be listed as not uploaded, and this upload ends. What has arrived stays.`} yes="Finish without them" onYes={giveUp} busy={busy} />}
        </>
      )}

      {stage === 'preparing' && (
        <Card>
          <H2>Checking your files</H2>
          <Bar label="Checksums" detail={`${bytes(hashed)} of ${bytes(total)}`} pct={total ? Math.min(100, Math.round((hashed / total) * 100)) : 100} />
          <Body muted>Nothing is sent yet.</Body>
        </Card>
      )}

      {stage === 'plan' && plan && target && (
        <>
          <Headline over={`Ready to upload to ${providerName(target.provider)} ${target.account ?? ''}`} value={bytes(toSend.bytes)} under={files1(toSend.files)} />
          <Card>
            <Fact name="Will be skipped" value={`${count(skipped.files)} · ${bytes(skipped.bytes)}`} />
            <Fact name="Blocked by policy" value={`${count(plan.summary.block?.files ?? 0)}`} />
          </Card>
          {gone.files > 0 && (
            <Card>
              <H2>Not found among the files you picked ({count(gone.files)})</H2>
              <Names files={missing} />
              <Body muted style={{ fontSize: 13 }}>You can pick more files now, or upload the others first.</Body>
              {picker}
            </Card>
          )}
          {sensitive.files > 0 && <ApprovalNote files={sensitive.files} admin={admin} />}
          {jobId && <LeftBehindCard jobId={jobId} />}
          {plan.preflight.map((i) => <Note key={i.code} tone={i.blocking ? 'bad' : 'info'}>{i.message}</Note>)}
          <Body muted style={{ fontSize: 13 }}>File contents pass through the Databunk server while they are uploaded. They are not stored there, and each file is checked by SHA-256 after it arrives. Keep Databunk open until it finishes.</Body>
          <Button label={`${started ? 'Upload' : 'Approve and upload'} ${files1(toSend.files)}`} onPress={upload} busy={busy} disabled={!!blockedIssue || toSend.files === 0 || (sensitive.files > 0 && !admin)} />
          {!resume && <Button kind="secondary" label="Change my choices" onPress={() => { setError(null); setStage('setup'); }} disabled={busy} />}
        </>
      )}

      {stage === 'sending' && (
        <Card>
          <Body style={{ fontWeight: '700' }}>{paused ? 'Paused' : 'Uploading'}</Body>
          <Bar label="Verified" detail={`${count(progress?.verified.files ?? 0)} files · ${bytes(progress?.verified.bytes ?? 0)}`} pct={progress?.percent ?? 0} />
          <Body muted>{bytes(sentBytes)} sent this session · {count(progress?.failed.files ?? 0)} failed</Body>
          {!paused && (
            <>
              <Body muted>You can look at other screens, but keep Databunk open. Closing it pauses the upload.</Body>
              <Button kind="secondary" label="Pause" onPress={() => { stop.current = true; }} />
            </>
          )}
          {paused && gone.files === 0 && <Button label="Continue" onPress={upload} busy={busy} />}
          {paused && gone.files > 0 && (
            <>
              <Body>{files1(gone.files)} could not be sent, because {gone.files === 1 ? 'it was' : 'they were'} not among the files you picked:</Body>
              <Names files={missing} />
              {picker}
              <Confirm label="Finish without these files" question={`${files1(gone.files)} will be listed as not uploaded, and this upload ends. What has arrived stays.`} yes="Finish without them" onYes={giveUp} busy={busy} />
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
            <Fact name="Audit log chain" value={`${report.audit.ok ? 'Intact' : 'Check needed'}`} />
          </Card>
          {report.failed_files.length > 0 && (
            <Card>
              <H2>Files that did not upload</H2>
              {report.failed_files.slice(0, 10).map((f) => <Row key={f.path} left={<><Body style={{ fontWeight: '600' }}>{f.path}</Body><Body muted style={{ fontSize: 13 }}>{f.reason}</Body></>} />)}
            </Card>
          )}
          {jobId && <LeftBehindCard jobId={jobId} />}
          <Body muted style={{ fontSize: 13 }}>The files on this device are untouched.</Body>
          <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: 12 }}>
            <Button label="Upload more files" onPress={() => { if (resume) return onFresh(); setStage('setup'); setFiles([]); setPlan(null); setReport(null); setProgress(null); setSentBytes(0); }} />
            <Button kind="secondary" label="See all moves" onPress={() => { onState(null, null); go({ name: 'moves' }); }} />
          </View>
        </>
      )}
    </View>
  );
}
