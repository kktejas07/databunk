import { StyleSheet, Text, View } from 'react-native';
import { colors, fontFamily } from '../theme';

type Props = {
  count: number | null;
};

function formatCount(count: number): string {
  try {
    return count.toLocaleString('en-US');
  } catch {
    return String(count);
  }
}

function labelFor(count: number | null): string {
  if (count === null) return 'Be one of the first to join';
  if (count === 0) return 'Be the first to join';
  if (count === 1) return '1 person is already waiting';
  return `${formatCount(count)} people are already waiting`;
}

export function WaitingCount({ count }: Props) {
  return (
    <View accessibilityLiveRegion="polite">
      <Text style={styles.label}>{labelFor(count)}</Text>
    </View>
  );
}

const styles = StyleSheet.create({
  label: {
    fontFamily,
    fontSize: 13,
    color: colors.textMuted,
  },
});
