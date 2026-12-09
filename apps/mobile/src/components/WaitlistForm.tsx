import { LinearGradient } from 'expo-linear-gradient';
import { useState } from 'react';
import {
  ActivityIndicator,
  Platform,
  Pressable,
  StyleSheet,
  Text,
  TextInput,
  View,
  useWindowDimensions,
} from 'react-native';
import { ApiError, joinWaitlist, type JoinResult } from '../api';
import { content } from '../content';
import { colors, fontFamily } from '../theme';

type Props = {
  onJoined: (result: JoinResult) => void;
};

type Status = 'idle' | 'loading' | 'success' | 'error';

const emailPattern = /^[^\s@]+@[^\s@]+\.[^\s@]{2,}$/;

export function WaitlistForm({ onJoined }: Props) {
  const { width } = useWindowDimensions();
  const stacked = width < 480;

  const [email, setEmail] = useState('');
  const [status, setStatus] = useState<Status>('idle');
  const [message, setMessage] = useState('');

  const isLoading = status === 'loading';

  async function handleSubmit() {
    if (isLoading) return;

    const trimmed = email.trim();

    if (!emailPattern.test(trimmed)) {
      setStatus('error');
      setMessage('Please enter a valid email address.');
      return;
    }

    setStatus('loading');
    setMessage('');

    try {
      const result = await joinWaitlist(trimmed);
      onJoined(result);
      setStatus('success');
      setMessage(
        result.status === 'already_joined'
          ? "You're already on the list — we'll be in touch at launch."
          : "You're on the list. We'll email you the moment we open the doors.",
      );
    } catch (error) {
      setStatus('error');
      setMessage(
        error instanceof ApiError ? error.message : 'Something went wrong. Please try again.',
      );
    }
  }

  function reset() {
    setEmail('');
    setStatus('idle');
    setMessage('');
  }

  if (status === 'success') {
    return (
      <View style={styles.success} accessibilityLiveRegion="polite">
        <View style={styles.checkCircle}>
          <Text style={styles.checkMark}>✓</Text>
        </View>
        <View style={styles.successCopy}>
          <Text style={styles.successTitle}>You&apos;re in.</Text>
          <Text style={styles.successText}>{message}</Text>
          <Pressable onPress={reset} accessibilityRole="button" hitSlop={8}>
            <Text style={styles.link}>Add another email</Text>
          </Pressable>
        </View>
      </View>
    );
  }

  return (
    <View style={styles.wrapper}>
      <View style={[styles.field, stacked && styles.fieldStacked]}>
        <TextInput
          value={email}
          onChangeText={(value) => {
            setEmail(value);
            if (status === 'error') {
              setStatus('idle');
              setMessage('');
            }
          }}
          placeholder={content.inputPlaceholder}
          placeholderTextColor={colors.textFaint}
          keyboardType="email-address"
          inputMode="email"
          autoCapitalize="none"
          autoCorrect={false}
          autoComplete="email"
          textContentType="emailAddress"
          returnKeyType="go"
          onSubmitEditing={handleSubmit}
          editable={!isLoading}
          style={[styles.input, stacked && styles.inputStacked]}
          accessibilityLabel="Email address"
          testID="waitlist-email"
        />

        <Pressable
          onPress={handleSubmit}
          disabled={isLoading}
          accessibilityRole="button"
          accessibilityLabel={content.buttonLabel}
          testID="waitlist-submit"
          style={({ pressed }) => [
            styles.buttonPressable,
            stacked && styles.buttonStacked,
            pressed && !isLoading && styles.buttonPressed,
            isLoading && styles.buttonDisabled,
          ]}
        >
          <LinearGradient
            colors={['#9C7BFF', '#6C4BFF']}
            start={{ x: 0, y: 0 }}
            end={{ x: 1, y: 1 }}
            style={styles.button}
          >
            {isLoading ? (
              <ActivityIndicator color={colors.white} size="small" />
            ) : (
              <Text style={styles.buttonText}>{content.buttonLabel}</Text>
            )}
          </LinearGradient>
        </Pressable>
      </View>

      {status === 'error' && message ? (
        <Text style={styles.error} accessibilityLiveRegion="polite">
          {message}
        </Text>
      ) : (
        <Text style={styles.footnote}>{content.footnote}</Text>
      )}
    </View>
  );
}

const styles = StyleSheet.create({
  wrapper: {
    width: '100%',
    gap: 12,
  },
  field: {
    flexDirection: 'row',
    gap: 10,
    width: '100%',
  },
  fieldStacked: {
    flexDirection: 'column',
  },
  input: {
    flex: 1,
    minWidth: 0,
    height: 52,
    paddingHorizontal: 18,
    borderRadius: 14,
    backgroundColor: colors.surface,
    borderWidth: 1,
    borderColor: colors.border,
    color: colors.text,
    fontFamily,
    fontSize: 15,
    ...Platform.select({
      web: { outlineStyle: 'none' } as object,
      default: {},
    }),
  },
  inputStacked: {
    flexGrow: 0,
    flexShrink: 0,
    flexBasis: 52,
    minHeight: 52,
    width: '100%',
  },
  buttonPressable: {
    borderRadius: 14,
  },
  buttonStacked: {
    width: '100%',
  },
  buttonPressed: {
    opacity: 0.88,
    transform: [{ scale: 0.99 }],
  },
  buttonDisabled: {
    opacity: 0.75,
  },
  button: {
    height: 52,
    minWidth: 150,
    paddingHorizontal: 22,
    borderRadius: 14,
    alignItems: 'center',
    justifyContent: 'center',
  },
  buttonText: {
    fontFamily,
    fontSize: 15,
    fontWeight: '700',
    color: colors.white,
    letterSpacing: 0.2,
  },
  footnote: {
    fontFamily,
    fontSize: 12,
    color: colors.textFaint,
  },
  error: {
    fontFamily,
    fontSize: 13,
    color: colors.danger,
  },
  success: {
    flexDirection: 'row',
    alignItems: 'flex-start',
    gap: 14,
    padding: 18,
    borderRadius: 16,
    backgroundColor: 'rgba(52, 211, 153, 0.08)',
    borderWidth: 1,
    borderColor: 'rgba(52, 211, 153, 0.28)',
  },
  checkCircle: {
    width: 34,
    height: 34,
    borderRadius: 17,
    backgroundColor: 'rgba(52, 211, 153, 0.18)',
    alignItems: 'center',
    justifyContent: 'center',
  },
  checkMark: {
    fontSize: 17,
    fontWeight: '800',
    color: colors.success,
  },
  successCopy: {
    flex: 1,
    gap: 4,
  },
  successTitle: {
    fontFamily,
    fontSize: 16,
    fontWeight: '700',
    color: colors.text,
  },
  successText: {
    fontFamily,
    fontSize: 13,
    lineHeight: 19,
    color: colors.textMuted,
  },
  link: {
    marginTop: 4,
    fontFamily,
    fontSize: 12,
    fontWeight: '600',
    color: colors.accentAlt,
    textDecorationLine: 'underline',
  },
});
