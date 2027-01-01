import { useEffect, useState } from 'react';
import { View } from 'react-native';
import { Connection, Health, runHealthCheck } from '../api';
import { bytes, count, providerName } from '../format';
import { colors } from '../theme';
import { Bar, Body, Button, Card, Chip, ErrorText, H1, Row } from '../ui';

const IDLE_CHOICES = [{ label: '6 months', days: 180 }, { label: '1 year', days: 365 }, { label: '2 years', days: 730 }, { label: '3 years', days: 1095 }];
const TIER_COLORS: Record<string, string> = { 'Under 1 year': colors.periwinkle, '1-2 years': colors.periwinkle, '2-3 years': '#5B6CF0', '3+ years': colors.primary };

export function HealthScreen({ connection, onBack, onMove }: { connection: Connection; onBack: () => void; onMove: () => void }) {
  const [days, setDays] = useState(365);
  const [report, setReport] = useState<Health | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(true);

  useEffect(() => {
    let alive = true;
    setBusy(true); setError(null);
    runHealthCheck(connection, days)
      .then((r) => { if (alive) setReport(r); })
      .catch((e) => { if (alive) setError(e instanceof Error ? e.message : 'The check failed'); })
      .finally(() => { if (alive) setBusy(false); });
    return () => { alive = false; };
  }, [connection, days]);

  const maxType = Math.max(1, ...(report?.by_type.map((t) => t.bytes) ?? [1]));
  const maxTier = Math.max(1, ...Object.values(report?.idle.tiers ?? {}).map((t) => t.bytes), 1);

  return (
    <View style={{ gap: 16 }}>
      <Button kind="secondary" label="Back" onPress={onBack} />
      <H1>Drive health check</H1>
      <Button label="Plan a move" onPress={onMove} disabled={!report} />
      <Body muted>{providerName(connection.provider)} · {connection.account ?? ''} · read-only, nothing is downloaded or deleted</Body>
      <ErrorText message={error} />
      {busy && <Body muted>Checking your files. A large drive can take a few minutes.</Body>}
      {report && (
        <>
          <View style={{ backgroundColor: colors.ink, borderRadius: 18, padding: 20, gap: 4 }}>
            <Body style={{ color: colors.onInkMuted, fontSize: 13 }}>You could move less</Body>
            <Body style={{ color: colors.white, fontSize: 32, lineHeight: 38, fontWeight: '700' }}>{bytes(report.migrate_less.bytes_if_skip_duplicates_and_idle)}</Body>
            <Body style={{ color: colors.onInkMuted }}>of {bytes(report.scanned.bytes)} by skipping exact duplicates and files not used for {days >= 365 ? `${days / 365 === 1 ? '1 year' : `${(days / 365).toFixed(days % 365 ? 1 : 0)} years`}` : '6 months'}. These are suggestions. You choose what to skip.</Body>
          </View>

          <Card>
            <Row left={<Body muted>Files checked</Body>} right={<Body style={{ fontWeight: '700' }}>{count(report.scanned.files)} · {bytes(report.scanned.bytes)}</Body>} />
            <Row left={<Body muted>Exact duplicates</Body>} right={<Body style={{ fontWeight: '700' }}>{count(report.duplicates.extra_copies)} · {bytes(report.duplicates.reclaimable_bytes)}</Body>} />
            <Row left={<Body muted>Same name, other place</Body>} right={<Body style={{ fontWeight: '700' }}>{count(report.same_name.groups)} {report.same_name.groups === 1 ? 'group' : 'groups'}</Body>} />
            <Row left={<Body muted>Junk and empty files</Body>} right={<Body style={{ fontWeight: '700' }}>{count(report.junk.files)}</Body>} />
          </Card>

          <Card>
            <Body style={{ fontWeight: '700' }}>Files nobody has used</Body>
            <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: 8 }}>
              {IDLE_CHOICES.map((c) => <Chip key={c.days} label={c.label} on={days === c.days} onPress={() => setDays(c.days)} />)}
            </View>
            {Object.entries(report.idle.tiers).map(([name, t]) => (
              <Bar key={name} label={name} detail={`${count(t.files)} files · ${bytes(t.bytes)}`} pct={(t.bytes / maxTier) * 100} color={TIER_COLORS[name]} />
            ))}
            <Body muted style={{ fontSize: 13 }}>Last used is the later of last opened and last edited. Idle does not mean safe to delete, so nothing is removed.</Body>
          </Card>

          <Card>
            <Body style={{ fontWeight: '700' }}>By file type</Body>
            {report.by_type.map((t) => (
              <Bar key={t.category} label={t.category} detail={`${count(t.files)} files · ${bytes(t.bytes)}`} pct={(t.bytes / maxType) * 100} />
            ))}
          </Card>

          {report.duplicates.top.length > 0 && (
            <Card>
              <Body style={{ fontWeight: '700' }}>Biggest duplicate groups</Body>
              {report.duplicates.top.slice(0, 5).map((g) => (
                <Row key={g.keep} left={<><Body style={{ fontWeight: '600' }}>{g.keep}</Body><Body muted style={{ fontSize: 13 }}>{g.copies.length} extra {g.copies.length === 1 ? 'copy' : 'copies'}</Body></>} right={<Body style={{ fontWeight: '700' }}>{bytes(g.reclaimable_bytes)}</Body>} />
              ))}
            </Card>
          )}

          {report.same_name.top.length > 0 && (
            <Card>
              <Body style={{ fontWeight: '700' }}>Same name, different place</Body>
              {report.same_name.top.slice(0, 5).map((g) => (
                <Row key={g.name} left={<><Body style={{ fontWeight: '600' }}>{g.name}</Body><Body muted style={{ fontSize: 13 }}>{g.paths.length} places · {g.verdict}</Body></>} />
              ))}
            </Card>
          )}

          {(report.scanned.skipped_google_native > 0 || report.scanned.no_hash_so_not_compared > 0) && (
            <View style={{ backgroundColor: colors.warnBg, borderColor: colors.warnBorder, borderWidth: 1, borderRadius: 14, padding: 14, gap: 4 }}>
              <Body style={{ color: colors.warnText, fontWeight: '700' }}>What this check cannot see</Body>
              <Body style={{ color: colors.warnText }}>{count(report.scanned.skipped_google_native)} Google Docs, Sheets and Slides have no size to compare. {count(report.scanned.no_hash_so_not_compared)} files have no content fingerprint, so they are matched by name and size only.</Body>
            </View>
          )}
        </>
      )}
    </View>
  );
}
