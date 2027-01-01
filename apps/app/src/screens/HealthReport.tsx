import { useEffect, useState } from 'react';
import { View } from 'react-native';
import { Connection, Health, runHealthCheck } from '../api';
import { bytes, count, providerName } from '../format';
import { colors } from '../theme';
import { Bar, Body, Button, Card, Chip, Columns, ErrorText, Fact, H1, H2, Headline, Loading, Note, Row, TextButton } from '../ui';

const IDLE_CHOICES = [{ label: '6 months', days: 180 }, { label: '1 year', days: 365 }, { label: '2 years', days: 730 }, { label: '3 years', days: 1095 }];
const TIER_COLORS: Record<string, string> = { 'Under 1 year': colors.periwinkle, '1-2 years': colors.periwinkle, '2-3 years': '#5B6CF0', '3+ years': colors.primary };

/** A check of a large drive takes minutes, so its result is kept until the person signs out or asks again. */
const kept = new Map<string, Health>();
export const forgetChecks = () => kept.clear();

export function HealthScreen({ connection, onBack, onMove }: { connection: Connection; onBack: () => void; onMove: () => void }) {
  const [days, setDays] = useState(365);
  const [report, setReport] = useState<Health | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(true);

  const [again, setAgain] = useState(0);

  useEffect(() => {
    const key = `${connection._id} ${days}`;
    const old = kept.get(key);
    setError(null);
    if (old) { setReport(old); setBusy(false); return; }
    let alive = true;
    setBusy(true);
    runHealthCheck(connection, days)
      .then((r) => { if (alive) { kept.set(key, r); setReport(r); } })
      .catch((e) => { if (alive) setError(e instanceof Error ? e.message : 'The check failed'); })
      .finally(() => { if (alive) setBusy(false); });
    return () => { alive = false; };
  }, [connection, days, again]);

  const saving = report?.migrate_less.bytes_if_skip_duplicates_and_idle ?? 0;
  const maxType = Math.max(1, ...(report?.by_type.map((t) => t.bytes) ?? [1]));
  const maxTier = Math.max(1, ...Object.values(report?.idle.tiers ?? {}).map((t) => t.bytes), 1);

  return (
    <View style={{ gap: 16 }}>
      <TextButton icon="back" label="Cloud accounts" onPress={onBack} />
      <H1>Drive health check</H1>
      <Body muted>{providerName(connection.provider)} · {connection.account ?? ''} · read-only, nothing is downloaded or deleted</Body>
      <ErrorText message={error} />
      {busy && <Loading text="Checking your files. A large drive can take a few minutes." />}
      {!busy && error && <Button kind="secondary" label="Try again" onPress={() => setAgain(again + 1)} />}
      {report && (
        <>
          {saving > 0
            ? <Headline over="You could leave behind" value={bytes(saving)} under={`of ${bytes(report.scanned.bytes)}, by skipping exact duplicates and files not used for ${IDLE_CHOICES.find((c) => c.days === days)!.label}. This is a suggestion. You choose what to skip.`} />
            : <Headline over="In this account" value={bytes(report.scanned.bytes)} under="We found no exact duplicates and no unused files to skip." />}
          <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: 12 }}>
            <Button label="Plan a move" onPress={onMove} />
            <Button kind="secondary" label="Check again" onPress={() => { kept.clear(); setAgain(again + 1); }} busy={busy} />
          </View>

          <Columns>
          <Card>
            <Fact name="Files checked" value={`${count(report.scanned.files)} · ${bytes(report.scanned.bytes)}`} />
            <Fact name="Exact duplicates" value={`${count(report.duplicates.extra_copies)} · ${bytes(report.duplicates.reclaimable_bytes)}`} />
            <Fact name="Same name, other place" value={`${count(report.same_name.groups)} ${report.same_name.groups === 1 ? 'group' : 'groups'}`} />
            <Fact name="Junk and empty files" value={`${count(report.junk.files)}`} />
          </Card>

          <Card>
            <H2>Files nobody has used</H2>
            <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: 8 }}>
              {IDLE_CHOICES.map((c) => <Chip key={c.days} label={c.label} on={days === c.days} onPress={() => setDays(c.days)} />)}
            </View>
            {Object.entries(report.idle.tiers).map(([name, t]) => (
              <Bar key={name} label={name} detail={`${count(t.files)} files · ${bytes(t.bytes)}`} pct={(t.bytes / maxTier) * 100} color={TIER_COLORS[name]} />
            ))}
            <Body muted style={{ fontSize: 13 }}>Last used is the later of last opened and last edited. Idle does not mean safe to delete, so nothing is removed.</Body>
          </Card>

          <Card>
            <H2>By file type</H2>
            {report.by_type.map((t) => (
              <Bar key={t.category} label={t.category} detail={`${count(t.files)} files · ${bytes(t.bytes)}`} pct={(t.bytes / maxType) * 100} />
            ))}
          </Card>

          {report.duplicates.top.length > 0 && (
            <Card>
              <H2>Biggest duplicate groups</H2>
              {report.duplicates.top.slice(0, 5).map((g) => (
                <Row key={g.keep} left={<><Body style={{ fontWeight: '600' }}>{g.keep}</Body><Body muted style={{ fontSize: 13 }}>{g.copies.length} extra {g.copies.length === 1 ? 'copy' : 'copies'}</Body></>} right={<Body style={{ fontWeight: '700' }}>{bytes(g.reclaimable_bytes)}</Body>} />
              ))}
            </Card>
          )}

          {report.same_name.top.length > 0 && (
            <Card>
              <H2>Same name, different place</H2>
              {report.same_name.top.slice(0, 5).map((g) => (
                <Row key={g.name} left={<><Body style={{ fontWeight: '600' }}>{g.name}</Body><Body muted style={{ fontSize: 13 }}>{g.paths.length} places · {g.verdict}</Body></>} />
              ))}
            </Card>
          )}

          </Columns>

          {(report.scanned.skipped_google_native > 0 || report.scanned.no_hash_so_not_compared > 0) && (
            <Note tone="warn">
              <Body style={{ color: colors.warnText, fontWeight: '700' }}>What this check cannot see</Body>
              <Body style={{ color: colors.warnText }}>{count(report.scanned.skipped_google_native)} Google Docs, Sheets and Slides have no size to compare. {count(report.scanned.no_hash_so_not_compared)} files have no content fingerprint, so they are matched by name and size only.</Body>
            </Note>
          )}
        </>
      )}
    </View>
  );
}
