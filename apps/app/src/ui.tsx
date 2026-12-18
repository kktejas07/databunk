import { ReactNode } from 'react';
import { ActivityIndicator, Pressable, StyleProp, StyleSheet, Text, TextInput, TextInputProps, TextStyle, View, ViewStyle } from 'react-native';
import { colors, fonts } from './theme';

export function H1({ children }: { children: ReactNode }) {
  return <Text accessibilityRole="header" style={s.h1}>{children}</Text>;
}
export function Body({ children, muted, style }: { children: ReactNode; muted?: boolean; style?: StyleProp<TextStyle> }) {
  return <Text style={[s.body, muted && { color: colors.muted }, style]}>{children}</Text>;
}
export function Card({ children, style }: { children: ReactNode; style?: StyleProp<ViewStyle> }) {
  return <View style={[s.card, style]}>{children}</View>;
}
export function Row({ left, right }: { left: ReactNode; right?: ReactNode }) {
  return (
    <View style={s.row}>
      <View style={{ flex: 1 }}>{left}</View>
      {right}
    </View>
  );
}

export function Button({ label, onPress, kind = 'primary', busy, disabled }:
  { label: string; onPress: () => void; kind?: 'primary' | 'secondary' | 'danger'; busy?: boolean; disabled?: boolean }) {
  const off = busy || disabled;
  return (
    <Pressable accessibilityRole="button" accessibilityState={{ disabled: !!off, busy: !!busy }} disabled={off} onPress={onPress}
      style={({ pressed }) => [s.btn, kind === 'primary' && s.btnPrimary, kind !== 'primary' && s.btnSecondary, off && { opacity: 0.55 }, pressed && { opacity: 0.8 }]}>
      {busy ? <ActivityIndicator color={kind === 'primary' ? colors.white : colors.primary} /> :
        <Text style={[s.btnText, kind === 'primary' ? { color: colors.white } : { color: kind === 'danger' ? colors.danger : colors.text }]}>{label}</Text>}
    </Pressable>
  );
}

export function Field(props: TextInputProps & { label: string }) {
  const { label, ...rest } = props;
  return (
    <View style={{ gap: 6 }}>
      <Text style={s.label}>{label}</Text>
      <TextInput accessibilityLabel={label} placeholderTextColor="#8A97A5" autoCapitalize="none" style={s.input} {...rest} />
    </View>
  );
}

export function Chip({ label, on, onPress }: { label: string; on: boolean; onPress: () => void }) {
  return (
    <Pressable accessibilityRole="button" accessibilityState={{ selected: on }} onPress={onPress} style={[s.chip, on && s.chipOn]}>
      <Text style={[s.chipText, on && { color: colors.white }]}>{label}</Text>
    </Pressable>
  );
}

export function Bar({ label, detail, pct, color = colors.primary }: { label: string; detail: string; pct: number; color?: string }) {
  return (
    <View style={{ gap: 6 }}>
      <View style={s.row}>
        <Text style={[s.body, { fontWeight: '600', flex: 1 }]}>{label}</Text>
        <Text style={[s.body, { color: colors.muted }]}>{detail}</Text>
      </View>
      <View style={s.track}><View style={[s.fill, { width: `${Math.max(2, Math.min(100, pct))}%`, backgroundColor: color }]} /></View>
    </View>
  );
}

export function ErrorText({ message }: { message: string | null }) {
  return message ? <Text accessibilityRole="alert" style={s.error}>{message}</Text> : null;
}

const s = StyleSheet.create({
  h1: { fontFamily: fonts.heading, fontSize: 28, lineHeight: 33, fontWeight: '700', color: colors.text },
  body: { fontFamily: fonts.body, fontSize: 15, lineHeight: 22, color: colors.text },
  label: { fontFamily: fonts.body, fontSize: 13, color: colors.muted },
  card: { backgroundColor: colors.card, borderColor: colors.border, borderWidth: 1, borderRadius: 16, padding: 16, gap: 12 },
  row: { flexDirection: 'row', alignItems: 'center', gap: 12 },
  btn: { minHeight: 48, borderRadius: 14, paddingHorizontal: 18, alignItems: 'center', justifyContent: 'center' },
  btnPrimary: { backgroundColor: colors.primary },
  btnSecondary: { backgroundColor: colors.card, borderWidth: 1, borderColor: '#B8C4CF' },
  btnText: { fontFamily: fonts.body, fontSize: 16, fontWeight: '600' },
  input: { minHeight: 48, borderRadius: 12, borderWidth: 1, borderColor: colors.border, backgroundColor: colors.card, paddingHorizontal: 14, fontSize: 16, color: colors.text, fontFamily: fonts.body },
  chip: { paddingVertical: 8, paddingHorizontal: 14, borderRadius: 10, borderWidth: 1, borderColor: colors.border, backgroundColor: colors.card },
  chipOn: { backgroundColor: colors.primary, borderColor: colors.primary },
  chipText: { fontFamily: fonts.body, fontSize: 14, fontWeight: '600', color: colors.text },
  track: { height: 10, borderRadius: 999, backgroundColor: colors.track },
  fill: { height: 10, borderRadius: 999 },
  error: { fontFamily: fonts.body, fontSize: 14, color: colors.danger },
});
