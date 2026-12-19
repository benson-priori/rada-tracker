import {
  ApiError,
  formatCountdown,
  OTP_RESEND_COOLDOWN_SECONDS,
  resendSecondsRemaining,
  serverNowMs,
} from "@rada/api-client";
import { normaliseEmail } from "@rada/contracts";
import { colors } from "@rada/design-tokens";
import { useRestartHold } from "@rada/native-runtime";
import { useCallback, useEffect, useRef, useState } from "react";
import {
  ActivityIndicator,
  KeyboardAvoidingView,
  Modal,
  Platform,
  ScrollView,
  StyleSheet,
  Text,
  TextInput,
  View,
} from "react-native";
import { SafeAreaView } from "react-native-safe-area-context";

import { NativeButton } from "./controls";
interface AuthActions {
  sendCode: (email: string) => Promise<string | null>;
  verifyCode: (
    email: string,
    code: string,
  ) => Promise<{
    enrolled: boolean;
    pending: boolean;
  }>;
}

function useOtpForm(actions: AuthActions) {
  const [email, setEmail] = useState("");
  const [code, setCode] = useState("");
  const [stage, setStage] = useState<"email" | "code">("email");
  const [message, setMessage] = useState("");
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const [deadlineMs, setDeadlineMs] = useState<number | null>(null);
  const [nowMs, setNowMs] = useState(() => serverNowMs());
  const running = useRef(false);
  const resendSeconds = resendSecondsRemaining(deadlineMs, nowMs);
  useEffect(() => {
    if (stage !== "code" || deadlineMs === null || resendSeconds <= 0) {
      return;
    }
    const timer = setInterval(() => setNowMs(serverNowMs()), 500);

    return () => clearInterval(timer);
  }, [stage, deadlineMs, resendSeconds]);
  const startCooldown = useCallback((seconds = OTP_RESEND_COOLDOWN_SECONDS) => {
    const now = serverNowMs();
    setNowMs(now);
    setDeadlineMs(now + Math.max(0, seconds) * 1000);
  }, []);
  const submit = useCallback(async () => {
    if (running.current) {
      return;
    }
    const target = normaliseEmail(email);
    if (!target) {
      setMessage("Enter a valid email address.");

      return;
    }
    if (stage === "code" && !/^\d{6}$/.test(code)) {
      setMessage("Enter the six digit code sent to your email.");

      return;
    }
    running.current = true;
    setPending(true);
    setError(null);
    setMessage("");
    try {
      if (stage === "email") {
        const shown = await actions.sendCode(target);
        setEmail(target);
        setStage("code");
        setCode(shown ?? "");
        startCooldown();
      } else {
        const result = await actions.verifyCode(target, code);
        setCode("");
        if (result.enrolled) {
          setStage("email");
          setDeadlineMs(null);
          setMessage(
            result.pending
              ? "This phone is waiting for approval from the Rada office. Once they approve it, request a new code to sign in."
              : "Phone registered. Request a new code to finish signing in.",
          );
        }
      }
    } catch (caught) {
      setError(caught);
    } finally {
      running.current = false;
      setPending(false);
    }
  }, [actions, email, code, stage, startCooldown]);
  const resend = useCallback(async () => {
    if (running.current || resendSeconds > 0) {
      return;
    }
    const target = normaliseEmail(email);
    if (!target) {
      return;
    }
    running.current = true;
    setPending(true);
    setError(null);
    setMessage("");
    try {
      setCode((await actions.sendCode(target)) ?? "");
      setMessage("A new code was sent to your email.");
      startCooldown();
    } catch (caught) {
      if (caught instanceof ApiError && caught.status === 429 && caught.retryAfter) {
        startCooldown(caught.retryAfter);
      }
      setError(caught);
    } finally {
      running.current = false;
      setPending(false);
    }
  }, [actions, email, resendSeconds, startCooldown]);
  const restart = () => {
    if (pending) {
      return;
    }
    setCode("");
    setStage("email");
    setDeadlineMs(null);
    setError(null);
    setMessage("");
  };

  return {
    email,
    setEmail,
    code,
    setCode,
    stage,
    message,
    error,
    pending,
    resendSeconds,
    submit,
    resend,
    restart,
  };
}

export function NativeAuthScreen({ title, actions }: { title: string; actions: AuthActions }) {
  const flow = useOtpForm(actions);
  useRestartHold();

  return (
    <SafeAreaView style={styles.safe}>
      <KeyboardAvoidingView
        style={styles.flex}
        behavior={Platform.OS === "ios" ? "padding" : "height"}
      >
        <ScrollView keyboardShouldPersistTaps="handled" contentContainerStyle={styles.content}>
          <View style={styles.brand}>
            <Text style={styles.wordmark}>rada</Text>
            <Text style={styles.brandSub}>{title}</Text>
          </View>
          <Text style={styles.eyebrow}>EVERY TRIP. EVERY SHILLING.</Text>
          <Text style={styles.title}>
            {flow.stage === "email" ? "Welcome back." : "One more check."}
          </Text>
          <Text style={styles.description}>
            {flow.stage === "email"
              ? "Use the email address registered to your account."
              : "Enter the six digit code from the email we sent. If the email says this app is not available to you, it says what to do."}
          </Text>
          {flow.stage === "email" ? (
            <View>
              <Text style={styles.label}>Email address</Text>
              <TextInput
                accessibilityLabel="Email address"
                style={styles.input}
                keyboardType="email-address"
                textContentType="emailAddress"
                autoComplete="email"
                autoCapitalize="none"
                autoCorrect={false}
                placeholder="you@example.com"
                placeholderTextColor={colors.muted}
                maxLength={254}
                value={flow.email}
                onChangeText={flow.setEmail}
              />
            </View>
          ) : (
            <View>
              <Text style={styles.label}>Six digit code</Text>
              <TextInput
                accessibilityLabel="Six digit code"
                style={styles.input}
                keyboardType="number-pad"
                textContentType="oneTimeCode"
                autoComplete="one-time-code"
                maxLength={6}
                value={flow.code}
                onChangeText={(value) => flow.setCode(value.replace(/\D/g, ""))}
              />
            </View>
          )}
          {flow.message ? (
            <Text style={styles.message} accessibilityRole="alert">
              {flow.message}
            </Text>
          ) : null}
          <NativeError error={flow.error} />
          <NativeButton
            label={
              flow.pending ? "Please wait…" : flow.stage === "email" ? "Send code" : "Verify code"
            }
            disabled={flow.pending}
            onPress={() => void flow.submit()}
          />
          {flow.stage === "code" ? (
            <>
              <NativeButton
                label={
                  flow.resendSeconds > 0
                    ? `Resend code in ${formatCountdown(flow.resendSeconds)}`
                    : "Resend code"
                }
                disabled={flow.pending || flow.resendSeconds > 0}
                onPress={() => void flow.resend()}
              />
              <NativeButton label="Change email" disabled={flow.pending} onPress={flow.restart} />
            </>
          ) : null}
          <Text style={styles.note}>
            Keep your verification code private. A replacement technician phone may need approval.
          </Text>
        </ScrollView>
      </KeyboardAvoidingView>
    </SafeAreaView>
  );
}

export function NativeError({ error }: { error: unknown }) {
  if (!error) {
    return null;
  }
  const message =
    error instanceof ApiError ? error.message : "The request could not be completed. Try again.";

  return (
    <Text accessibilityRole="alert" style={styles.error}>
      {message}
      {error instanceof ApiError && error.reference ? `\nReference: ${error.reference}` : ""}
    </Text>
  );
}

export function NativeTrustNotice({ trust }: { trust: "ok" | "update_due" | "pin_failed" }) {
  if (trust === "ok") {
    return null;
  }

  return (
    <SafeAreaView edges={["top", "left", "right"]}>
      <Text accessibilityRole="alert" style={styles.error}>
        {trust === "pin_failed"
          ? "Rada could not confirm this connection is secure, so it did not connect. Try another network, or update the app."
          : "Update the app soon to keep connecting securely."}
      </Text>
    </SafeAreaView>
  );
}

export function NativeLoading({ overlay = false }: { overlay?: boolean }) {
  const content = (
    <View style={styles.loading}>
      <ActivityIndicator size="large" color={colors.night} />
      <Text style={styles.description}>Opening your workspace…</Text>
    </View>
  );

  return overlay ? (
    <Modal transparent={false} visible animationType="none" onRequestClose={() => {}}>
      {content}
    </Modal>
  ) : (
    content
  );
}
const styles = StyleSheet.create({
  safe: {
    flex: 1,
    backgroundColor: colors.card,
  },
  flex: {
    flex: 1,
  },
  content: {
    flexGrow: 1,
    justifyContent: "center",
    padding: 26,
    gap: 20,
  },
  brand: {
    flexDirection: "row",
    alignItems: "center",
    gap: 12,
    marginBottom: 38,
  },
  wordmark: {
    fontSize: 36,
    fontWeight: "800",
    letterSpacing: -2,
    color: colors.night,
  },
  brandSub: {
    color: colors.muted,
    fontSize: 13,
  },
  eyebrow: {
    color: colors.muted,
    fontSize: 10,
    fontWeight: "700",
    letterSpacing: 1.3,
  },
  title: {
    fontSize: 32,
    fontWeight: "700",
    color: colors.night,
    letterSpacing: -1,
  },
  description: {
    color: colors.muted,
    fontSize: 14,
    lineHeight: 23,
  },
  label: {
    fontSize: 12,
    fontWeight: "600",
    marginBottom: 8,
    color: colors.ink,
  },
  input: {
    minHeight: 52,
    borderWidth: 1,
    borderColor: colors.line,
    padding: 14,
    borderRadius: 10,
    fontSize: 17,
    color: colors.ink,
    backgroundColor: colors.card,
  },
  note: {
    fontSize: 11,
    lineHeight: 18,
    color: colors.muted,
  },
  error: {
    color: colors.danger,
    backgroundColor: colors.dangerSoft,
    padding: 14,
    borderRadius: 10,
    fontSize: 12,
    lineHeight: 20,
  },
  message: {
    color: colors.warning,
    backgroundColor: colors.warningSoft,
    padding: 14,
    borderRadius: 10,
    lineHeight: 21,
  },
  loading: {
    flex: 1,
    backgroundColor: colors.ground,
    alignItems: "center",
    justifyContent: "center",
    gap: 18,
  },
});
