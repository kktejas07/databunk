import { Children, ReactNode, useState } from 'react';
import { ActivityIndicator, Pressable, StyleProp, StyleSheet, Text, TextInput, TextInputProps, TextStyle, View, ViewStyle, useWindowDimensions } from 'react-native';
import { Icon, IconName } from './Icon';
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

/** Wide enough for the side menu and cards next to each other. */
export const useWide = () => useWindowDimensions().width >= 900;

/** The heading of a card. */
export function H2({ children }: { children: ReactNode }) {
  return <Text accessibilityRole="header" aria-level={2} style={s.h2}>{children}</Text>;
}

/** Cards next to each other on a wide screen, under each other on a phone. */
export function Columns({ children }: { children: ReactNode }) {
  const wide = useWide();
  return <View style={wide ? s.columns : { gap: 16 }}>{Children.toArray(children).map((c, i) => <View key={i} style={wide ? s.column : undefined}>{c}</View>)}</View>;
}

/** Full width on a phone; as wide as its words on a computer. */
export function Button({ label, onPress, kind = 'primary', busy, disabled }:
  { label: string; onPress: () => void; kind?: 'primary' | 'secondary' | 'danger'; busy?: boolean; disabled?: boolean }) {
  const off = busy || disabled;
  const wide = useWide();
  return (
    <Pressable accessibilityRole="button" accessibilityLabel={label} accessibilityState={{ disabled: !!off, busy: !!busy }} disabled={off} onPress={onPress}
      style={({ pressed }) => [s.btn, wide && { alignSelf: 'flex-start', minWidth: 140 }, kind === 'primary' ? s.btnPrimary : s.btnSecondary, kind === 'danger' && { borderColor: colors.danger }, off && { opacity: 0.55 }, pressed && { opacity: 0.8 }]}>
      {busy ? <ActivityIndicator color={kind === 'primary' ? colors.white : colors.primary} /> :
        <Text style={[s.btnText, kind === 'primary' ? { color: colors.white } : { color: kind === 'danger' ? colors.danger : colors.text }]}>{label}</Text>}
    </Pressable>
  );
}

/** A quiet action, written as a link. */
export function TextButton({ label, onPress, icon, tone = colors.primary, busy }: { label: string; onPress: () => void; icon?: IconName; tone?: string; busy?: boolean }) {
  return (
    <Pressable accessibilityRole="button" accessibilityLabel={label} disabled={busy} onPress={onPress} style={({ pressed }) => [s.textBtn, (pressed || busy) && { opacity: 0.6 }]}>
      {icon && <Icon name={icon} size={18} color={tone} />}
      <Text style={[s.textBtnText, { color: tone }]}>{label}</Text>
    </Pressable>
  );
}

/** Asks once more before something that is hard to undo. */
export function Confirm({ label, question, yes, onYes, busy }: { label: string; question: string; yes: string; onYes: () => void; busy?: boolean }) {
  const [asking, setAsking] = useState(false);
  if (!asking) return <TextButton label={label} tone={colors.danger} onPress={() => setAsking(true)} busy={busy} />;
  return (
    <View style={{ gap: 10 }}>
      <Body>{question}</Body>
      <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: 10 }}>
        <Button kind="danger" label={yes} onPress={() => { setAsking(false); onYes(); }} busy={busy} />
        <Button kind="secondary" label="Cancel" onPress={() => setAsking(false)} />
      </View>
    </View>
  );
}

/** One choice of several, with a line that says what it means. */
export function Option({ title, hint, on, onPress, multiple }: { title: string; hint?: string; on: boolean; onPress: () => void; multiple?: boolean }) {
  return (
    <Pressable role={multiple ? 'checkbox' : 'radio'} aria-checked={on} accessibilityLabel={title} onPress={onPress} style={[s.option, on && s.optionOn]}>
      <View style={[s.mark, multiple && { borderRadius: 6 }, on && { backgroundColor: colors.primary, borderColor: colors.primary }]}>{on && <Icon name="check" size={14} color={colors.white} />}</View>
      <View style={{ flex: 1 }}>
        <Body style={{ fontWeight: '600' }}>{title}</Body>
        {!!hint && <Body muted style={{ fontSize: 13, lineHeight: 19 }}>{hint}</Body>}
      </View>
    </Pressable>
  );
}

const TONES = { good: [colors.goodBg, colors.good], warn: [colors.warnBg, colors.warnText], bad: [colors.dangerBg, colors.danger], info: [colors.tint, colors.text] } as const;
export function Note({ tone = 'info', children }: { tone?: keyof typeof TONES; children: ReactNode }) {
  const [backgroundColor, color] = TONES[tone];
  return <View accessibilityRole={tone === 'bad' ? 'alert' : undefined} style={[s.note, { backgroundColor }]}>{typeof children === 'string' ? <Body style={{ color }}>{children}</Body> : children}</View>;
}
export function Tag({ tone = 'info', label }: { tone?: keyof typeof TONES; label: string }) {
  const [backgroundColor, color] = TONES[tone];
  return <View style={{ backgroundColor, borderRadius: 999, paddingHorizontal: 10, paddingVertical: 3 }}><Text style={{ fontFamily: fonts.body, fontSize: 12, fontWeight: '700', color }}>{label}</Text></View>;
}

/** The dark panel with the one number that matters on a screen. */
export function Headline({ over, value, under }: { over: string; value: string; under: string }) {
  return (
    <View style={{ backgroundColor: colors.ink, borderRadius: 18, padding: 20, gap: 4 }}>
      <Body style={{ color: colors.onInkMuted, fontSize: 13 }}>{over}</Body>
      <Text style={{ fontFamily: fonts.heading, color: colors.white, fontSize: 34, lineHeight: 42, fontWeight: '700' }}>{value}</Text>
      <Body style={{ color: colors.onInkMuted }}>{under}</Body>
    </View>
  );
}

export function Loading({ text = 'Loading…' }: { text?: string }) {
  return <View accessibilityLiveRegion="polite" style={{ flexDirection: 'row', gap: 12, alignItems: 'center', paddingVertical: 12 }}><ActivityIndicator color={colors.primary} /><Body muted style={{ flexShrink: 1 }}>{text}</Body></View>;
}

/** What to show when a list is still empty, and the one thing to do about it. */
export function Empty({ title, text, action, onPress }: { title: string; text: string; action?: string; onPress?: () => void }) {
  return <Card style={{ padding: 24 }}><H2>{title}</H2><Body muted>{text}</Body>{action && onPress && <Button label={action} onPress={onPress} />}</Card>;
}

/** Name on the left, value on the right. */
export function Fact({ name, value }: { name: string; value: string }) {
  return <Row left={<Body muted>{name}</Body>} right={<Body style={{ fontWeight: '700' }}>{value}</Body>} />;
}

export function Steps({ names, at }: { names: string[]; at: number }) {
  return (
    <View accessibilityLabel={`Step ${Math.min(at + 1, names.length)} of ${names.length}: ${names[Math.min(at, names.length - 1)]}`} style={{ flexDirection: 'row', gap: 8 }}>
      {names.map((n, i) => (
        <View key={n} style={{ flex: 1, gap: 6 }}>
          <View style={{ height: 4, borderRadius: 2, backgroundColor: i <= at ? colors.primary : colors.border }} />
          <Text style={{ fontFamily: fonts.body, fontSize: 13, fontWeight: i === at ? '700' : '500', color: i === at ? colors.text : colors.muted }}>{n}</Text>
        </View>
      ))}
    </View>
  );
}

export function Field(props: TextInputProps & { label: string }) {
  const { label, ...rest } = props;
  return (
    <View style={{ gap: 6 }}>
      <Text style={s.label}>{label}</Text>
      <TextInput accessibilityLabel={label} placeholderTextColor="#6B7A89" autoCapitalize="none" style={s.input} {...rest} />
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
      <View style={s.track}><View style={[s.fill, { width: `${pct > 0 ? Math.max(2, Math.min(100, pct)) : 0}%`, backgroundColor: color }]} /></View>
    </View>
  );
}

export function ErrorText({ message }: { message: string | null }) {
  return message ? <Note tone="bad">{message}</Note> : null;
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
  chip: { minHeight: 40, justifyContent: 'center', paddingVertical: 8, paddingHorizontal: 14, borderRadius: 10, borderWidth: 1, borderColor: colors.border, backgroundColor: colors.card },
  chipOn: { backgroundColor: colors.primary, borderColor: colors.primary },
  chipText: { fontFamily: fonts.body, fontSize: 14, fontWeight: '600', color: colors.text },
  track: { height: 10, borderRadius: 999, backgroundColor: colors.track },
  fill: { height: 10, borderRadius: 999 },
  h2: { fontFamily: fonts.heading, fontSize: 17, lineHeight: 24, fontWeight: '700', color: colors.text },
  columns: { flexDirection: 'row', flexWrap: 'wrap', gap: 16, alignItems: 'flex-start' },
  column: { flexGrow: 1, flexShrink: 1, flexBasis: '45%', minWidth: 320, gap: 16 },
  textBtn: { flexDirection: 'row', alignItems: 'center', gap: 4, minHeight: 44, alignSelf: 'flex-start' },
  textBtnText: { fontFamily: fonts.body, fontSize: 15, fontWeight: '600' },
  option: { flexDirection: 'row', gap: 12, padding: 14, borderRadius: 12, borderWidth: 1, borderColor: colors.border, backgroundColor: colors.card },
  optionOn: { borderColor: colors.primary, backgroundColor: colors.tint },
  mark: { width: 22, height: 22, borderRadius: 11, borderWidth: 2, borderColor: '#8FA0B0', alignItems: 'center', justifyContent: 'center', backgroundColor: colors.card },
  note: { borderRadius: 12, padding: 14, gap: 8 },
});
