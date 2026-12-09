import { LinearGradient } from 'expo-linear-gradient';
import { StyleSheet, View } from 'react-native';
import { colors } from '../theme';

type Props = {
  size?: number;
};

/** A small bar-chart mark inside a gradient tile — the Databunk "bunk" of data. */
export function BrandMark({ size = 40 }: Props) {
  const barWidth = Math.max(2, Math.round(size * 0.11));
  const heights = [0.34, 0.58, 0.82];
  const gap = Math.max(2, Math.round(size * 0.09));

  return (
    <LinearGradient
      colors={['#9C7BFF', '#5B3DF5']}
      start={{ x: 0, y: 0 }}
      end={{ x: 1, y: 1 }}
      style={[
        styles.tile,
        { width: size, height: size, borderRadius: size * 0.3 },
      ]}
    >
      <View style={[styles.bars, { gap }]}>
        {heights.map((height) => (
          <View
            key={height}
            style={{
              width: barWidth,
              height: size * height * 0.62,
              borderRadius: barWidth / 2,
              backgroundColor: colors.white,
              opacity: 0.92,
            }}
          />
        ))}
      </View>
      <View
        style={[
          styles.shine,
          { borderRadius: size * 0.3, borderTopLeftRadius: size * 0.3 },
        ]}
      />
    </LinearGradient>
  );
}

const styles = StyleSheet.create({
  tile: {
    alignItems: 'center',
    justifyContent: 'center',
    overflow: 'hidden',
  },
  bars: {
    flexDirection: 'row',
    alignItems: 'flex-end',
  },
  shine: {
    position: 'absolute',
    top: 0,
    right: 0,
    bottom: 0,
    left: 0,
    borderWidth: 1,
    borderColor: 'rgba(255,255,255,0.35)',
    borderBottomColor: 'rgba(255,255,255,0.05)',
    borderRightColor: 'rgba(255,255,255,0.05)',
  },
});
