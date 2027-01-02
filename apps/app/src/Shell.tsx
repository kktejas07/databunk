import { ComponentRef, ReactNode, useEffect, useRef } from 'react';
import { Platform, Pressable, SafeAreaView, ScrollView, Text, View } from 'react-native';
import { Me } from './api';
import { BrandMark } from './BrandMark';
import { Icon, IconName } from './Icon';
import { Route, pathOf } from './router';
import { colors, fonts } from './theme';
import { useWide } from './ui';

type Item = { name: 'accounts' | 'upload' | 'moves' | 'devices' | 'team' | 'account'; label: string; short?: string; icon: IconName };
const ITEMS: Item[] = [
  { name: 'accounts', label: 'Cloud accounts', short: 'Accounts', icon: 'cloud' },
  { name: 'upload', label: 'Upload files', short: 'Upload', icon: 'upload' },
  { name: 'moves', label: 'Moves', icon: 'moves' },
  { name: 'devices', label: 'Devices', icon: 'device' },
  { name: 'team', label: 'Team', icon: 'team' },
  { name: 'account', label: 'Your account', short: 'You', icon: 'account' },
];
const ROLE_NAMES = { owner: 'Owner', admin: 'Admin', operator: 'Operator', auditor: 'Auditor', user: 'User' } as const;
export const roleName = (r: Me['role']) => ROLE_NAMES[r];

/** What this role can open. On a phone, devices and team are under "You", so the bar keeps four places. */
export function allowed(me: Me): Item['name'][] {
  if (me.role === 'auditor') return ['moves', 'account'];
  return me.role === 'owner' || me.role === 'admin' ? ['accounts', 'upload', 'moves', 'devices', 'team', 'account'] : ['accounts', 'upload', 'moves', 'devices', 'account'];
}

/** The menu item a screen belongs to. */
export const menuOf = (r: Route): Item['name'] => (r.name === 'check' || r.name === 'move' ? 'accounts' : r.name === 'plan' ? 'moves' : r.name === 'password' ? 'account' : r.name);

/** The logo and menu around every signed-in screen: on the left on a computer, along the bottom on a phone. */
export function Shell({ me, route, go, uploading, children }: { me: Me; route: Route; go: (r: Route) => void; uploading: string | null; children: ReactNode }) {
  const wide = useWide();
  const scroller = useRef<ComponentRef<typeof ScrollView>>(null);
  const path = pathOf(route);
  useEffect(() => { scroller.current?.scrollTo({ y: 0, animated: false }); }, [path]);
  const can = allowed(me);
  const items = ITEMS.filter((i) => can.includes(i.name) && (wide || !['devices', 'team'].includes(i.name)));
  const here = menuOf(route);
  const current = items.some((i) => i.name === here) ? here : 'account';

  const link = (i: Item) => {
    const on = current === i.name;
    const color = wide ? (on ? colors.white : colors.onInkMuted) : on ? colors.primary : colors.muted;
    const text = (wide ? i.label : i.short ?? i.label) + (i.name === 'upload' && uploading ? ` · ${uploading}` : '');
    return (
      <Pressable key={i.name} accessibilityRole="link" accessibilityLabel={text} aria-current={on ? 'page' : undefined} onPress={() => go({ name: i.name })}
        style={wide
          ? { flexDirection: 'row', alignItems: 'center', gap: 12, minHeight: 46, paddingHorizontal: 12, borderRadius: 12, backgroundColor: on ? colors.panel : 'transparent' }
          : { flex: 1, alignItems: 'center', justifyContent: 'center', gap: 2, minHeight: 58 }}>
        <Icon name={i.icon} color={color} />
        <Text numberOfLines={1} style={{ fontFamily: fonts.body, fontSize: wide ? 15 : 12, fontWeight: on ? '700' : '600', color }}>{text}</Text>
      </Pressable>
    );
  };
  const brand = (
    <View style={{ flexDirection: 'row', alignItems: 'center', gap: 10 }}>
      <BrandMark size={wide ? 36 : 30} />
      <Text style={{ fontFamily: fonts.heading, fontSize: wide ? 18 : 16, fontWeight: '700', color: wide ? colors.white : colors.text }}>Databunk</Text>
    </View>
  );
  const page = (
    <ScrollView ref={scroller} style={{ flex: 1 }} contentContainerStyle={{ padding: wide ? 40 : 20, paddingBottom: 48, alignItems: 'center' }} keyboardShouldPersistTaps="handled">
      <View role="main" style={{ width: '100%', maxWidth: wide ? 920 : 600 }}>{children}</View>
    </ScrollView>
  );

  return (
    <SafeAreaView style={{ flex: 1, flexDirection: wide ? 'row' : 'column', backgroundColor: colors.ground }}>
      {wide ? (
        <View role="navigation" aria-label="Main menu" style={{ width: 248, backgroundColor: colors.ink, padding: 20, gap: 28 }}>
          {brand}
          <View style={{ gap: 4, flex: 1 }}>{items.filter((i) => i.name !== 'account').map(link)}</View>
          <View style={{ gap: 4 }}>
            {link(ITEMS[ITEMS.length - 1])}
            <Text numberOfLines={1} style={{ fontFamily: fonts.body, fontSize: 13, color: colors.onInkMuted, paddingHorizontal: 12 }}>{me.name ?? me.email} · {roleName(me.role)}</Text>
          </View>
        </View>
      ) : <View style={{ paddingHorizontal: 20, paddingTop: Platform.OS === 'android' ? 36 : 12, paddingBottom: 12, backgroundColor: colors.card, borderBottomWidth: 1, borderColor: colors.border }}>{brand}</View>}
      {page}
      {!wide && <View role="navigation" aria-label="Main menu" style={{ flexDirection: 'row', backgroundColor: colors.card, borderTopWidth: 1, borderColor: colors.border }}>{items.map(link)}</View>}
    </SafeAreaView>
  );
}
