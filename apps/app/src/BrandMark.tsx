import { View } from 'react-native';
import { colors } from './theme';

/** The Databunk mark, as on the website: the data in its old place, and its checked copy in the new one. */
export function BrandMark({ size = 36 }: { size?: number }) {
  const u = size / 64;
  const bunk = (top: number, color: string) => (
    <View style={{ position: 'absolute', left: 13 * u, top: top * u, width: 38 * u, height: 12 * u, borderRadius: 6 * u, backgroundColor: color, justifyContent: 'center' }}>
      <View style={{ marginLeft: 5.8 * u, width: 4.4 * u, height: 4.4 * u, borderRadius: 2.2 * u, backgroundColor: colors.panel }} />
    </View>
  );
  return <View accessibilityElementsHidden aria-hidden style={{ width: size, height: size, borderRadius: 14 * u, backgroundColor: colors.panel }}>{bunk(17, colors.periwinkle)}{bunk(35, colors.white)}</View>;
}
