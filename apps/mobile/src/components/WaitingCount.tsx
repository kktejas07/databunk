import { StyleSheet, Text, View } from 'react-native';
import { colors, fontFamily } from '../theme';

type Props = {
  count: number | null;
};

const avatarColors = ['#8B9CFF', '#C5CDFF', '#F4A261', '#7FB6FF', '#FBBF24'];
const avatarInitials = ['A', 'M', 'J', 'K', 'S'];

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
  const showAvatars = count === null || count > 0;

  return (
    <View style={styles.row} accessibilityLiveRegion="polite">
      {showAvatars ? (
        <View style={styles.avatars}>
          {avatarColors.map((color, index) => (
            <View
              key={color}
              style={[
                styles.avatar,
                { backgroundColor: color, marginLeft: index === 0 ? 0 : 3 },
              ]}
            >
              <Text style={styles.avatarText}>{avatarInitials[index]}</Text>
            </View>
          ))}
        </View>
      ) : null}
      <Text style={styles.label}>{labelFor(count)}</Text>
    </View>
  );
}

const styles = StyleSheet.create({
  row: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 10,
    flexWrap: 'wrap',
  },
  avatars: {
    flexDirection: 'row',
    alignItems: 'center',
  },
  avatar: {
    width: 26,
    height: 26,
    borderRadius: 13,
    alignItems: 'center',
    justifyContent: 'center',
    borderWidth: 2,
    borderColor: colors.background,
  },
  avatarText: {
    fontFamily,
    fontSize: 10,
    fontWeight: '700',
    color: 'rgba(8, 10, 20, 0.78)',
  },
  label: {
    fontFamily,
    fontSize: 13,
    color: colors.textMuted,
  },
});
