import { LinearGradient } from 'expo-linear-gradient';
import { StatusBar } from 'expo-status-bar';
import { useEffect, useRef, useState } from 'react';
import {
  AccessibilityInfo,
  Animated,
  KeyboardAvoidingView,
  Linking,
  Platform,
  Pressable,
  ScrollView,
  StyleSheet,
  Text,
  View,
  useWindowDimensions,
} from 'react-native';
import { SafeAreaProvider, useSafeAreaInsets } from 'react-native-safe-area-context';
import { fetchStats, type JoinResult } from './src/api';
import { BrandMark } from './src/components/BrandMark';
import { Countdown } from './src/components/Countdown';
import { WaitingCount } from './src/components/WaitingCount';
import { WaitlistForm } from './src/components/WaitlistForm';
import { content } from './src/content';
import { colors, fontFamily, headingFontFamily, layout } from './src/theme';

function ComingSoon() {
  const insets = useSafeAreaInsets();
  const { width } = useWindowDimensions();
  const compact = width < 460;

  const [count, setCount] = useState<number | null>(null);
  const [reduceMotion, setReduceMotion] = useState(false);
  const entrance = useRef(new Animated.Value(0)).current;

  useEffect(() => {
    let active = true;

    fetchStats()
      .then((stats) => {
        if (active) setCount(stats.count);
      })
      .catch(() => {
        // The counter is a nice-to-have; the page still works without it.
      });

    return () => {
      active = false;
    };
  }, []);

  useEffect(() => {
    AccessibilityInfo.isReduceMotionEnabled?.()
      .then(setReduceMotion)
      .catch(() => undefined);
  }, []);

  useEffect(() => {
    if (reduceMotion) {
      entrance.setValue(1);
      return;
    }

    Animated.timing(entrance, {
      toValue: 1,
      duration: 700,
      useNativeDriver: Platform.OS !== 'web',
    }).start();
  }, [entrance, reduceMotion]);

  const handleJoined = (result: JoinResult) => setCount(result.count);

  const accentIndex = content.headline.indexOf(content.headlineAccent);
  const hasAccent = content.headlineAccent.length > 0 && accentIndex >= 0;
  const before = hasAccent ? content.headline.slice(0, accentIndex) : content.headline;
  const after = hasAccent
    ? content.headline.slice(accentIndex + content.headlineAccent.length)
    : '';
  const translateY = entrance.interpolate({ inputRange: [0, 1], outputRange: [18, 0] });

  return (
    <View style={styles.root}>
      <StatusBar style="light" />
      <LinearGradient
        colors={['#171A38', '#12142B', '#0C0E20']}
        locations={[0, 0.55, 1]}
        style={StyleSheet.absoluteFill}
      />

      <View pointerEvents="none" style={StyleSheet.absoluteFill}>
        <LinearGradient
          colors={['rgba(139,156,255,0.26)', 'rgba(139,156,255,0)']}
          style={[styles.glow, styles.glowTop]}
        />
        <LinearGradient
          colors={['rgba(59,75,219,0.22)', 'rgba(59,75,219,0)']}
          style={[styles.glow, styles.glowBottom]}
        />
      </View>

      <KeyboardAvoidingView
        behavior={Platform.OS === 'ios' ? 'padding' : undefined}
        style={styles.flex}
      >
        <ScrollView
          contentContainerStyle={[
            styles.scroll,
            { paddingTop: insets.top + 24, paddingBottom: insets.bottom + 24 },
          ]}
          keyboardShouldPersistTaps="handled"
          showsVerticalScrollIndicator={false}
        >
          <Animated.View
            style={[
              styles.shell,
              compact && styles.shellCompact,
              { opacity: entrance, transform: [{ translateY }] },
            ]}
          >
            <View style={styles.header}>
              <View style={styles.brandRow}>
                <BrandMark size={compact ? 34 : 40} />
                <Text style={styles.brandName}>{content.brand}</Text>
              </View>

              <View style={styles.badge}>
                <View style={styles.badgeDot} />
                <Text style={styles.badgeText}>{content.badge}</Text>
              </View>
            </View>

            <View style={styles.eyebrow}>
              <View style={styles.eyebrowDot} />
              <Text style={styles.eyebrowText}>{content.eyebrow}</Text>
            </View>

            <Text
              style={[styles.headline, compact && styles.headlineCompact]}
              accessibilityRole="header"
            >
              {before}
              {hasAccent ? (
                <Text style={styles.headlineAccent}>{content.headlineAccent}</Text>
              ) : null}
              {after}
            </Text>

            <Text style={styles.description}>{content.description}</Text>

            <View style={styles.countdownWrap}>
              <Countdown targetIso={content.launchDate} />
            </View>

            <View style={styles.formSection}>
              <Text style={styles.formTitle}>{content.formTitle}</Text>
              <WaitlistForm onJoined={handleJoined} />
              <WaitingCount count={count} />
            </View>

            <View style={styles.divider} />

            <View style={styles.footer}>
              <Text style={styles.footerText}>{content.footer}</Text>
              {Platform.OS === 'web' && content.legal ? (
                <>
                  <Text {...{ href: '/privacy' }} accessibilityRole="link" style={styles.footerLink}>Privacy policy</Text>
                  <Text {...{ href: '/terms' }} accessibilityRole="link" style={styles.footerLink}>Terms of use</Text>
                </>
              ) : null}
              <Pressable
                onPress={() => {
                  Linking.openURL(`mailto:${content.email}`).catch(() => undefined);
                }}
                accessibilityRole="link"
                hitSlop={8}
              >
                <Text style={styles.footerLink}>{content.email}</Text>
              </Pressable>
            </View>
          </Animated.View>
        </ScrollView>
      </KeyboardAvoidingView>
    </View>
  );
}

export default function App() {
  return (
    <SafeAreaProvider>
      <ComingSoon />
    </SafeAreaProvider>
  );
}

const styles = StyleSheet.create({
  root: {
    flex: 1,
    backgroundColor: colors.background,
  },
  flex: {
    flex: 1,
  },
  scroll: {
    flexGrow: 1,
    justifyContent: 'center',
    alignItems: 'center',
    paddingHorizontal: 20,
  },
  glow: {
    position: 'absolute',
    borderRadius: 999,
  },
  glowTop: {
    width: 460,
    height: 460,
    top: -180,
    right: -120,
  },
  glowBottom: {
    width: 380,
    height: 380,
    bottom: -160,
    left: -140,
  },
  shell: {
    width: '100%',
    maxWidth: layout.maxWidth,
    padding: 44,
    borderRadius: layout.radius,
    backgroundColor: 'rgba(255, 255, 255, 0.035)',
    borderWidth: 1,
    borderColor: colors.border,
    gap: 22,
    ...Platform.select({
      web: {
        boxShadow: '0 40px 120px rgba(0, 0, 0, 0.55), 0 1px 0 rgba(255,255,255,0.06) inset',
        backdropFilter: 'blur(18px)',
      } as object,
      ios: {
        shadowColor: '#000000',
        shadowOpacity: 0.45,
        shadowRadius: 40,
        shadowOffset: { width: 0, height: 24 },
      },
      android: {
        elevation: 12,
      },
    }),
  },
  shellCompact: {
    padding: 24,
    borderRadius: 22,
    gap: 18,
  },
  header: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    gap: 12,
  },
  brandRow: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 12,
  },
  brandName: {
    fontFamily: headingFontFamily,
    fontSize: 18,
    fontWeight: '700',
    letterSpacing: -0.2,
    color: colors.text,
  },
  badge: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 7,
    paddingHorizontal: 12,
    paddingVertical: 6,
    borderRadius: 999,
    backgroundColor: colors.surface,
    borderWidth: 1,
    borderColor: colors.border,
  },
  badgeDot: {
    width: 6,
    height: 6,
    borderRadius: 3,
    backgroundColor: colors.accent,
  },
  badgeText: {
    fontFamily,
    fontSize: 11,
    fontWeight: '600',
    letterSpacing: 0.6,
    textTransform: 'uppercase',
    color: colors.textMuted,
  },
  eyebrow: {
    flexDirection: 'row',
    alignItems: 'center',
    alignSelf: 'flex-start',
    gap: 8,
    paddingHorizontal: 12,
    paddingVertical: 7,
    borderRadius: 999,
    backgroundColor: 'rgba(139, 156, 255, 0.12)',
    borderWidth: 1,
    borderColor: 'rgba(139, 156, 255, 0.32)',
  },
  eyebrowDot: {
    width: 7,
    height: 7,
    borderRadius: 4,
    backgroundColor: colors.accent,
  },
  eyebrowText: {
    fontFamily,
    fontSize: 11,
    fontWeight: '700',
    letterSpacing: 1.1,
    textTransform: 'uppercase',
    color: '#C5CDFF',
  },
  headline: {
    fontFamily: headingFontFamily,
    fontSize: 46,
    lineHeight: 52,
    fontWeight: '800',
    letterSpacing: -1.4,
    color: colors.text,
  },
  headlineCompact: {
    fontSize: 34,
    lineHeight: 40,
    letterSpacing: -0.9,
  },
  headlineAccent: {
    color: colors.accent,
  },
  description: {
    fontFamily,
    fontSize: 16,
    lineHeight: 26,
    color: colors.textMuted,
    maxWidth: 520,
  },
  countdownWrap: {
    width: '100%',
  },
  formSection: {
    gap: 14,
    width: '100%',
    marginTop: 4,
  },
  formTitle: {
    fontFamily,
    fontSize: 13,
    fontWeight: '700',
    letterSpacing: 1,
    textTransform: 'uppercase',
    color: colors.textFaint,
  },
  divider: {
    height: 1,
    width: '100%',
    backgroundColor: colors.border,
    marginTop: 6,
  },
  footer: {
    flexDirection: 'row',
    flexWrap: 'wrap',
    alignItems: 'center',
    justifyContent: 'space-between',
    gap: 8,
  },
  footerText: {
    fontFamily,
    fontSize: 12,
    color: colors.textFaint,
  },
  footerLink: {
    fontFamily,
    fontSize: 12,
    fontWeight: '600',
    color: colors.textMuted,
  },
});
