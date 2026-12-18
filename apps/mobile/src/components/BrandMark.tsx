import { View } from 'react-native';
import { colors } from '../theme';

type Props = {
  size?: number;
};

/** Two stacked "bunks": the data in its old place and its verified copy in the new one. */
export function BrandMark({ size = 40 }: Props) {
  const unit = size / 64;
  const tile = '#1D2042';
  const bunk = (top: number, color: string) => (
    <View
      style={{
        position: 'absolute',
        left: 13 * unit,
        top: top * unit,
        width: 38 * unit,
        height: 12 * unit,
        borderRadius: 6 * unit,
        backgroundColor: color,
        justifyContent: 'center',
      }}
    >
      <View
        style={{
          marginLeft: 5.8 * unit,
          width: 4.4 * unit,
          height: 4.4 * unit,
          borderRadius: 2.2 * unit,
          backgroundColor: tile,
        }}
      />
    </View>
  );

  return (
    <View
      accessibilityRole="image"
      accessibilityLabel="Databunk"
      style={{ width: size, height: size, borderRadius: 14 * unit, backgroundColor: tile }}
    >
      {bunk(17, colors.accent)}
      {bunk(35, colors.white)}
    </View>
  );
}
