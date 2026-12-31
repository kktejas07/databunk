import { useEffect, useState } from 'react';
import { View } from 'react-native';
import { LeftBehind, leftBehind } from './api';
import { bytes, count } from './format';
import { Body, Button, Card, ErrorText } from './ui';

/** Names the files the plan leaves behind, so nobody finds out later. Ten at first, then 100 at a time. */
export function LeftBehindCard({ jobId }: { jobId: string }) {
  const [files, setFiles] = useState<LeftBehind[]>([]);
  const [total, setTotal] = useState(0);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function more(from: number, limit: number) {
    setBusy(true); setError(null);
    try {
      const r = await leftBehind(jobId, from, limit);
      setTotal(r.total);
      setFiles((f) => [...f.slice(0, from), ...r.files]);
    } catch (e) { setError(e instanceof Error ? e.message : 'Could not load the list'); }
    finally { setBusy(false); }
  }
  useEffect(() => { void more(0, 10); }, [jobId]);

  if (total === 0 && !error) return null;
  return (
    <Card>
      <Body style={{ fontWeight: '700' }}>Files left behind ({count(total)})</Body>
      <Body muted style={{ fontSize: 13 }}>These are not copied. They stay where they are.</Body>
      {files.map((f) => (
        <View key={f.path} style={{ gap: 2 }}>
          <Body style={{ fontWeight: '600' }}>{f.path}</Body>
          <Body muted style={{ fontSize: 13 }}>{bytes(f.size)} · {f.reason}</Body>
        </View>
      ))}
      <ErrorText message={error} />
      {(files.length < total || error) && <Button kind="secondary" label={error ? 'Try again' : `Show more (${count(total - files.length)} left)`} onPress={() => { void more(files.length, files.length ? 100 : 10); }} busy={busy} />}
    </Card>
  );
}
