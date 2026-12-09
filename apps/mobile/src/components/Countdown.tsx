import { useEffect, useMemo, useState } from 'react';
import { StyleSheet, Text, View } from 'react-native';
import { colors, fontFamily, monoFontFamily } from '../theme';

type Props = {
  targetIso: string;
};

type Parts = {
  days: number;
  hours: number;
  minutes: number;
  seconds: number;
  done: boolean;
  invalid: boolean;
};

function diffParts(target: number, now: number): Parts {
  const remaining = Math.max(0, target - now);

  return {
    days: Math.floor(remaining / 86_400_000),
    hours: Math.floor((remaining / 3_600_000) % 24),
    minutes: Math.floor((remaining / 60_000) % 60),
    seconds: Math.floor((remaining / 1000) % 60),
    done: remaining <= 0,
    invalid: false,
  };
}

const pad = (value: number) => String(value).padStart(2, '0');

export function Countdown({ targetIso }: Props) {
  const target = useMemo(() => new Date(targetIso).getTime(), [targetIso]);
  const [now, setNow] = useState(() => Date.now());

  useEffect(() => {
    const id = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(id);
  }, []);

  if (!Number.isFinite(target)) return null;

  const parts = diffParts(target, now);

  if (parts.done) {
    return (
      <View style={styles.doneBox}>
        <View style={styles.pulse} />
        <Text style={styles.doneText}>Launching any moment now</Text>
      </View>
    );
  }

  const cells = [
    { label: 'Days', value: pad(parts.days) },
    { label: 'Hours', value: pad(parts.hours) },
    { label: 'Mins', value: pad(parts.minutes) },
    { label: 'Secs', value: pad(parts.seconds) },
  ];

  return (
    <View
      style={styles.row}
      accessible
      accessibilityLabel={`Launching in ${parts.days} days, ${parts.hours} hours and ${parts.minutes} minutes`}
    >
      {cells.map((cell) => (
        <View key={cell.label} style={styles.cell}>
          <Text style={styles.value} allowFontScaling={false}>
            {cell.value}
          </Text>
          <Text style={styles.label} allowFontScaling={false}>
            {cell.label}
          </Text>
        </View>
      ))}
    </View>
  );
}

const styles = StyleSheet.create({
  row: {
    flexDirection: 'row',
    gap: 10,
    width: '100%',
  },
  cell: {
    flex: 1,
    alignItems: 'center',
    paddingVertical: 12,
    borderRadius: 14,
    backgroundColor: colors.surface,
    borderWidth: 1,
    borderColor: colors.border,
  },
  value: {
    fontFamily: monoFontFamily,
    fontSize: 24,
    lineHeight: 28,
    fontWeight: '700',
    color: colors.text,
    fontVariant: ['tabular-nums'],
  },
  label: {
    marginTop: 4,
    fontFamily,
    fontSize: 10,
    letterSpacing: 1.2,
    textTransform: 'uppercase',
    color: colors.textFaint,
  },
  doneBox: {
    flexDirection: 'row',
    alignItems: 'center',
    alignSelf: 'flex-start',
    gap: 10,
    paddingHorizontal: 14,
    paddingVertical: 10,
    borderRadius: 999,
    backgroundColor: 'rgba(52, 211, 153, 0.12)',
    borderWidth: 1,
    borderColor: 'rgba(52, 211, 153, 0.35)',
  },
  pulse: {
    width: 8,
    height: 8,
    borderRadius: 4,
    backgroundColor: colors.success,
  },
  doneText: {
    fontFamily,
    fontSize: 13,
    fontWeight: '600',
    color: colors.success,
  },
});
