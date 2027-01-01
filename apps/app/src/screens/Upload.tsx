import { useEffect, useRef, useState } from 'react';
import { Platform, View } from 'react-native';
import {
  ApiError, CHUNK_SIZE, Connection, Layout, ManifestFile, Plan, Progress, Report, analyzeJob, approveJob, beginLocalUpload, createLocalJob, filesToSend,
  finishLocalFile, jobProgress, listConnections, finishJob, readReport, saveLayout, sendChunk, sendManifest, startJob,
} from '../api';
import { bytes, count, providerName } from '../format';
import { LocalFile, hashFile, pickFiles } from '../localFiles';
import { LeftBehindCard } from '../LeftBehindCard';
import { colors } from '../theme';
import { Bar, Body, Button, Card, Chip, ErrorText, H1, Row } from '../ui';

const LAYOUTS: { id: Layout; label: string }[] = [
  { id: 'keep', label: 'Keep my folders' },
  { id: 'by_type', label: 'By file type' },
  { id: 'by_type_year', label: 'By type and year' },
];

type Stage = 'setup' | 'preparing' | 'plan' | 'sending' | 'done';
const msg = (e: unknown) => (e instanceof Error ? e.message : 'Something went wrong');
const wait = (ms: number) => new Promise((r) => setTimeout(r, ms));

/** Sends one file. A chunk is tried three times. If the server lost its place (a restart), the file starts again from the beginning. */
async function sendFile(jobId: string, fileId: string, f: LocalFile, chunks: number, stopped: () => boolean, onBytes: (n: number) => void): Promise<'verified' | 'failed' | 'stopped'> {
  for (let round = 0; round < 3; round++) {
    let restart = false;
    for (let i = 0; i < chunks && !restart; i++) {
      if (stopped()) return 'stopped';
      const data = await f.read(i * CHUNK_SIZE, Math.min(CHUNK_SIZE, f.size - i * CHUNK_SIZE));
      for (let attempt = 0; ; attempt++) {
        try { await sendChunk(jobId, fileId, i, data); onBytes(data.length); break; }
        catch (e) {
          if (e instanceof ApiError && e.status === 409) { restart = true; break; }
          if (attempt >= 3) throw e;
          await wait(e instanceof ApiError && e.status === 429 ? 30000 : 1000 * 2 ** attempt);
        }
      }
    }
    if (restart) continue;
    const r = await finishLocalFile(jobId, fileId);
    if (r.state !== 'retry') return r.state;
  }
  return 'failed';
}

export function UploadScreen({ onBack }: { onBack: () => void }) {
  const [stage, setStage] = useState<Stage>('setup');
  const [targets, setTargets] = useState<Connection[]>([]);
  const [target, setTarget] = useState<Connection | null>(null);
  const [layout, setLayout] = useState<Layout>('keep');
  const [files, setFiles] = useState<LocalFile[]>([]);
  const [jobId, setJobId] = useState<string | null>(null);
  const [plan, setPlan] = useState<Plan | null>(null);
  const [hashed, setHashed] = useState(0);
  const [sentBytes, setSentBytes] = useState(0);
  const [progress, setProgress] = useState<Progress | null>(null);
  const [report, setReport] = useState<Report | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [paused, setPaused] = useState(false);
  const stop = useRef(false);
  const total = files.reduce((n, f) => n + f.size, 0);

  useEffect(() => {
    listConnections().then((all) => setTargets(all.filter((c) => c.access === 'full' && c.status === 'connected'))).catch((e) => setError(msg(e)));
    return () => { stop.current = true; };
  }, []);

  async function choose(folder: boolean) {
    setError(null);
    try {
      const picked = await pickFiles(folder);
      if (picked.length) setFiles(picked);
    } catch (e) { setError(msg(e)); }
  }

  async function prepare() {
    if (!target || !files.length) return;
    setError(null); setStage('preparing'); setHashed(0);
    try {
      const { id } = await createLocalJob(target);
      setJobId(id);
      const manifest: ManifestFile[] = [];
      for (const f of files) {
        manifest.push({ path: f.path, size: f.size, sha256: await hashFile(f, (n) => setHashed((h) => h + n)), mime: f.mime, modified_at: f.modifiedAt });
      }
      for (let i = 0; i < manifest.length; i += 2000) await sendManifest(id, manifest.slice(i, i + 2000), i + 2000 >= manifest.length);
      const p = await analyzeJob(id, null);
      await saveLayout(id, layout);
      setPlan(p); setStage('plan');
    } catch (e) { setError(msg(e)); setStage('setup'); }
  }

  async function upload(first: boolean) {
    if (!jobId || !target) return;
    setError(null); setBusy(true); setPaused(false); stop.current = false;
    try {
      if (first) { await approveJob(jobId); await startJob(jobId); }
      setStage('sending');
      await beginLocalUpload(jobId, target);
      const byPath = new Map(files.map((f) => [f.path, f]));
      for (;;) {
        const next = await filesToSend(jobId);
        if (next.files.length === 0) break;
        let progressed = false;
        for (const rf of next.files) {
          const f = byPath.get(rf.path);
          if (!f) throw new Error(`Pick ${rf.path} again to continue`);
          const r = await sendFile(jobId, rf.file_id, f, rf.chunk_count, () => stop.current, (n) => setSentBytes((b) => b + n));
          if (r === 'stopped') { setPaused(true); setProgress(await jobProgress(jobId)); return; }
          progressed = true;
          setProgress(await jobProgress(jobId));
        }
        if (!progressed) break;
      }
      await finishJob(jobId);
      setReport(await readReport(jobId));
      setStage('done');
    } catch (e) { setError(msg(e)); setPaused(true); }
    finally { setBusy(false); files.forEach((f) => f.close()); }
  }

  const transfer = plan?.summary.transfer ?? { files: 0, bytes: 0 };
  const skipped = plan?.summary.skip ?? { files: 0, bytes: 0 };
  const blockedIssue = plan?.preflight.find((i) => i.blocking);

  return (
    <View style={{ gap: 16 }}>
      {stage !== 'sending' && <Button kind="secondary" label="Back" onPress={onBack} />}
      <H1>Upload from this device</H1>
      <Body muted>Files are read on this {Platform.OS === 'web' ? 'computer' : 'phone'} and a checksum is made for each one before anything is sent. Nothing on this device is changed or deleted.</Body>
      <ErrorText message={error} />

      {stage === 'setup' && (
        <>
          <Card>
            <Body style={{ fontWeight: '700' }}>Upload to</Body>
            {targets.length === 0 && <Body muted>This needs an account that was connected with full access, so that files can be written into it.</Body>}
            <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: 8 }}>
              {targets.map((c) => <Chip key={c._id} label={`${providerName(c.provider)} ${c.account ?? ''}`} on={target?._id === c._id} onPress={() => setTarget(c)} />)}
            </View>
          </Card>
          <Card>
            <Body style={{ fontWeight: '700' }}>Files</Body>
            <Body muted>{files.length ? `${count(files.length)} files · ${bytes(total)} picked` : 'Nothing picked yet.'}</Body>
            <Button kind="secondary" label="Pick files" onPress={() => choose(false)} />
            {Platform.OS === 'web' && <Button kind="secondary" label="Pick a folder" onPress={() => choose(true)} />}
          </Card>
          <Card>
            <Body style={{ fontWeight: '700' }}>Folders at the destination</Body>
            <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: 8 }}>
              {LAYOUTS.map((l) => <Chip key={l.id} label={l.label} on={layout === l.id} onPress={() => setLayout(l.id)} />)}
            </View>
          </Card>
          <Button label="Build the plan" onPress={prepare} disabled={!target || files.length === 0} />
        </>
      )}

      {stage === 'preparing' && (
        <Card>
          <Body style={{ fontWeight: '700' }}>Checking your files</Body>
          <Bar label="Checksums" detail={`${bytes(hashed)} of ${bytes(total)}`} pct={total ? Math.min(100, Math.round((hashed / total) * 100)) : 100} />
          <Body muted>Nothing is sent yet.</Body>
        </Card>
      )}

      {stage === 'plan' && plan && target && (
        <>
          <View style={{ backgroundColor: colors.ink, borderRadius: 18, padding: 20, gap: 4 }}>
            <Body style={{ color: colors.onInkMuted, fontSize: 13 }}>Ready to upload to {providerName(target.provider)} {target.account ?? ''}</Body>
            <Body style={{ color: colors.white, fontSize: 32, lineHeight: 38, fontWeight: '700' }}>{bytes(transfer.bytes)}</Body>
            <Body style={{ color: colors.onInkMuted }}>{count(transfer.files)} files</Body>
          </View>
          <Card>
            <Row left={<Body muted>Will be skipped</Body>} right={<Body style={{ fontWeight: '700' }}>{count(skipped.files)} · {bytes(skipped.bytes)}</Body>} />
            <Row left={<Body muted>Blocked by policy</Body>} right={<Body style={{ fontWeight: '700' }}>{count(plan.summary.block?.files ?? 0)}</Body>} />
          </Card>
          {jobId && <LeftBehindCard jobId={jobId} />}
          {plan.preflight.map((i) => <Body key={i.code} style={{ color: i.blocking ? colors.danger : colors.muted }}>{i.message}</Body>)}
          <Body muted style={{ fontSize: 13 }}>File contents pass through the Databunk server while they are uploaded. They are not stored there, and each file is checked by SHA-256 after it arrives. Keep this screen open until it finishes.</Body>
          <Button label={`Approve and upload ${count(transfer.files)} files`} onPress={() => upload(true)} busy={busy} disabled={!!blockedIssue || transfer.files === 0} />
        </>
      )}

      {stage === 'sending' && (
        <Card>
          <Body style={{ fontWeight: '700' }}>{paused ? 'Paused' : 'Uploading'}</Body>
          <Bar label="Verified" detail={`${count(progress?.verified.files ?? 0)} files · ${bytes(progress?.verified.bytes ?? 0)}`} pct={progress?.percent ?? 0} />
          <Body muted>{bytes(sentBytes)} sent this session · {count(progress?.failed.files ?? 0)} failed</Body>
          {!paused && (
            <>
              <Body muted>Keep this screen open. Closing it pauses the upload.</Body>
              <Button kind="secondary" label="Pause" onPress={() => { stop.current = true; }} />
            </>
          )}
          {paused && <Button label="Continue" onPress={() => upload(false)} busy={busy} />}
        </Card>
      )}

      {stage === 'done' && report && (
        <>
          <Card>
            <Body style={{ fontWeight: '700' }}>Finished</Body>
            <Row left={<Body muted>Verified at the destination</Body>} right={<Body style={{ fontWeight: '700' }}>{count(report.totals.verified?.files ?? 0)} · {bytes(report.totals.verified?.bytes ?? 0)}</Body>} />
            <Row left={<Body muted>Skipped</Body>} right={<Body style={{ fontWeight: '700' }}>{count(report.totals.skip?.files ?? 0)}</Body>} />
            <Row left={<Body muted>Failed</Body>} right={<Body style={{ fontWeight: '700' }}>{count(report.totals.failed?.files ?? 0)}</Body>} />
            <Row left={<Body muted>Audit log chain</Body>} right={<Body style={{ fontWeight: '700' }}>{report.audit.ok ? 'Intact' : 'Check needed'}</Body>} />
          </Card>
          {report.failed_files.length > 0 && (
            <Card>
              <Body style={{ fontWeight: '700' }}>Files that did not upload</Body>
              {report.failed_files.slice(0, 10).map((f) => <Row key={f.path} left={<><Body style={{ fontWeight: '600' }}>{f.path}</Body><Body muted style={{ fontSize: 13 }}>{f.reason}</Body></>} />)}
            </Card>
          )}
          {jobId && <LeftBehindCard jobId={jobId} />}
          <Body muted style={{ fontSize: 13 }}>The files on this device are untouched.</Body>
          <Button label="Done" onPress={onBack} />
        </>
      )}
    </View>
  );
}
