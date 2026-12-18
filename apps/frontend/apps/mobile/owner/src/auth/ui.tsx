import { ApiError } from "@rada/api-client";
import { brand, brandFonts, MIN_INPUT_FONT_SIZE } from "@rada/design-tokens";
import { useRestartHold } from "@rada/native-runtime";
import type { ReactNode } from "react";
import {
  KeyboardAvoidingView,
  Modal,
  Platform,
  Pressable,
  ScrollView,
  StyleSheet,
  Text,
  TextInput,
  View,
} from "react-native";
import { SafeAreaView } from "react-native-safe-area-context";

import { GlanceIcon } from "./icons";
import { codeFromInput, GLANCE_WORDS, type GlanceKind, PIN_LENGTH, signInErrorText } from "./rules";

export function AuthFrame({ children }: { children: ReactNode }) {
  useRestartHold();

  return (
    <SafeAreaView style={styles.safe}>
      <KeyboardAvoidingView
        style={styles.flex}
        behavior={Platform.OS === "ios" ? "padding" : "height"}
      >
        <ScrollView keyboardShouldPersistTaps="handled" contentContainerStyle={styles.content}>
          {children}
        </ScrollView>
      </KeyboardAvoidingView>
    </SafeAreaView>
  );
}

export function Wordmark() {
  return <Text style={styles.wordmark}>rada</Text>;
}

export function Heading({ children }: { children: ReactNode }) {
  return (
    <Text accessibilityRole="header" style={styles.heading}>
      {children}
    </Text>
  );
}

export function Body({ children }: { children: ReactNode }) {
  return <Text style={styles.body}>{children}</Text>;
}

export function PrimaryButton({
  label,
  onPress,
  disabled = false,
}: {
  label: string;
  onPress: () => void;
  disabled?: boolean;
}) {
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityState={{ disabled }}
      disabled={disabled}
      onPress={onPress}
      style={({ pressed }) => [
        styles.primary,
        disabled && styles.disabled,
        pressed && styles.pressed,
      ]}
    >
      <Text style={styles.primaryText}>{label}</Text>
    </Pressable>
  );
}

export function LinkButton({
  label,
  onPress,
  disabled = false,
}: {
  label: string;
  onPress: () => void;
  disabled?: boolean;
}) {
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityState={{ disabled }}
      disabled={disabled}
      onPress={onPress}
      hitSlop={8}
      style={({ pressed }) => [styles.link, (disabled || pressed) && styles.pressed]}
    >
      <Text style={styles.linkText}>{label}</Text>
    </Pressable>
  );
}

export function EmailField({
  value,
  onChange,
  onSubmit,
}: {
  value: string;
  onChange: (value: string) => void;
  onSubmit: () => void;
}) {
  return (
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
        placeholderTextColor={brand.muted}
        maxLength={254}
        value={value}
        onChangeText={onChange}
        onSubmitEditing={onSubmit}
        returnKeyType="next"
      />
    </View>
  );
}

export function CodeField({
  value,
  onChange,
  onSubmit,
}: {
  value: string;
  onChange: (value: string) => void;
  onSubmit: () => void;
}) {
  return (
    <View>
      <Text style={styles.label}>Six digit code</Text>
      <TextInput
        accessibilityLabel="Six digit code"
        style={[styles.input, styles.code]}
        keyboardType="number-pad"
        textContentType="oneTimeCode"
        autoComplete="one-time-code"
        maxLength={6}
        value={value}
        onChangeText={(text) => onChange(codeFromInput(text))}
        onSubmitEditing={onSubmit}
      />
    </View>
  );
}

const KEYS = ["1", "2", "3", "4", "5", "6", "7", "8", "9", "glance", "0", "delete"] as const;

export function PinPad({
  value,
  onKey,
  glance,
  disabled = false,
}: {
  value: string;
  onKey: (key: string) => void;
  glance: GlanceKind | null;
  disabled?: boolean;
}) {
  return (
    <View style={styles.pad}>
      <View
        style={styles.dots}
        accessible
        accessibilityLabel={`${value.length} of ${PIN_LENGTH} digits entered`}
      >
        {Array.from({ length: PIN_LENGTH }, (_, index) => (
          <View key={index} style={[styles.dot, index < value.length && styles.dotFilled]} />
        ))}
      </View>
      <View style={styles.keys}>
        {KEYS.map((key) =>
          key === "glance" && !glance ? (
            <View key={key} style={styles.key} />
          ) : (
            <Pressable
              key={key}
              accessibilityRole="button"
              accessibilityLabel={
                key === "glance" && glance
                  ? `Use ${GLANCE_WORDS[glance].name}`
                  : key === "delete"
                    ? "Delete"
                    : key
              }
              disabled={disabled}
              onPress={() => onKey(key)}
              style={({ pressed }) => [styles.key, pressed && styles.keyPressed]}
            >
              {key === "glance" && glance ? (
                <GlanceIcon kind={glance} size={30} />
              ) : (
                <Text style={key === "delete" ? styles.keyGlyph : styles.keyDigit}>
                  {key === "delete" ? "✕" : key}
                </Text>
              )}
            </Pressable>
          ),
        )}
      </View>
    </View>
  );
}

export function Problem({ error }: { error: unknown }) {
  if (!error) {
    return null;
  }
  const text =
    typeof error === "string"
      ? error
      : error instanceof ApiError
        ? (signInErrorText(error.code, error.retryAfter) ?? error.message)
        : "That did not work. Check your connection and try again.";
  const reference =
    error instanceof ApiError && error.reference ? `\nReference: ${error.reference}` : "";

  return (
    <Text accessibilityRole="alert" style={styles.problem}>
      {text}
      {reference}
    </Text>
  );
}

export function Notice({ children }: { children: ReactNode }) {
  return (
    <Text accessibilityRole="alert" style={styles.notice}>
      {children}
    </Text>
  );
}

/** A sheet that slides up from the bottom, as the reports export sheet does. */
export function AuthSheet({
  visible,
  onDismiss,
  children,
}: {
  visible: boolean;
  onDismiss: () => void;
  children: ReactNode;
}) {
  return (
    <Modal transparent visible={visible} animationType="slide" onRequestClose={onDismiss}>
      <View style={styles.scrim}>
        <View style={styles.sheet}>{children}</View>
      </View>
    </Modal>
  );
}

export function SheetMark({ children }: { children: ReactNode }) {
  return <View style={styles.mark}>{children}</View>;
}

export function SheetChoice({
  cancelLabel,
  confirmLabel,
  onCancel,
  onConfirm,
}: {
  cancelLabel: string;
  confirmLabel: string;
  onCancel: () => void;
  onConfirm: () => void;
}) {
  return (
    <View style={styles.choice}>
      <Pressable
        accessibilityRole="button"
        onPress={onCancel}
        style={({ pressed }) => [styles.cancel, pressed && styles.pressed]}
      >
        <Text style={styles.cancelText}>{cancelLabel}</Text>
      </Pressable>
      <Pressable
        accessibilityRole="button"
        onPress={onConfirm}
        style={({ pressed }) => [styles.confirm, pressed && styles.pressed]}
      >
        <Text style={styles.confirmText}>{confirmLabel}</Text>
      </Pressable>
    </View>
  );
}

const styles = StyleSheet.create({
  safe: {
    flex: 1,
    backgroundColor: brand.cream,
  },
  flex: {
    flex: 1,
  },
  content: {
    flexGrow: 1,
    justifyContent: "center",
    padding: 26,
    gap: 18,
  },
  wordmark: {
    fontFamily: brandFonts.number,
    fontSize: 40,
    color: brand.navy,
    letterSpacing: -1.5,
    marginBottom: 24,
  },
  heading: {
    fontFamily: brandFonts.heading,
    fontSize: 30,
    color: brand.navy,
  },
  body: {
    fontFamily: brandFonts.text,
    fontSize: 16,
    lineHeight: 24,
    color: brand.muted,
  },
  label: {
    fontFamily: brandFonts.heading,
    fontSize: 14,
    color: brand.navy,
    marginBottom: 8,
  },
  input: {
    minHeight: 54,
    borderWidth: 1,
    borderColor: brand.line,
    borderRadius: 12,
    paddingHorizontal: 16,
    fontFamily: brandFonts.text,
    fontSize: Math.max(MIN_INPUT_FONT_SIZE, 18),
    color: brand.navy,
    backgroundColor: brand.paper,
  },
  code: {
    fontFamily: brandFonts.number,
    fontSize: 24,
    letterSpacing: 8,
  },
  primary: {
    minHeight: 54,
    borderRadius: 14,
    backgroundColor: brand.orange,
    alignItems: "center",
    justifyContent: "center",
    paddingHorizontal: 20,
  },
  primaryText: {
    fontFamily: brandFonts.heading,
    fontSize: 17,
    color: brand.navy,
  },
  disabled: {
    opacity: 0.5,
  },
  pressed: {
    opacity: 0.7,
  },
  link: {
    minHeight: 44,
    alignItems: "center",
    justifyContent: "center",
  },
  linkText: {
    fontFamily: brandFonts.heading,
    fontSize: 15,
    color: brand.navy,
  },
  pad: {
    gap: 28,
    alignItems: "center",
  },
  dots: {
    flexDirection: "row",
    gap: 18,
  },
  dot: {
    width: 16,
    height: 16,
    borderRadius: 8,
    borderWidth: 2,
    borderColor: brand.navy,
  },
  dotFilled: {
    backgroundColor: brand.navy,
  },
  keys: {
    flexDirection: "row",
    flexWrap: "wrap",
    width: 288,
    rowGap: 14,
    columnGap: 24,
  },
  key: {
    width: 80,
    height: 64,
    borderRadius: 32,
    alignItems: "center",
    justifyContent: "center",
  },
  keyPressed: {
    backgroundColor: brand.navySoft,
  },
  keyDigit: {
    fontFamily: brandFonts.number,
    fontSize: 28,
    color: brand.navy,
  },
  keyGlyph: {
    fontFamily: brandFonts.heading,
    fontSize: 24,
    color: brand.navy,
  },
  scrim: {
    flex: 1,
    justifyContent: "flex-end",
    backgroundColor: "rgba(3, 14, 84, 0.45)",
  },
  sheet: {
    backgroundColor: brand.paper,
    borderTopLeftRadius: 24,
    borderTopRightRadius: 24,
    padding: 18,
    paddingBottom: 28,
    gap: 12,
  },
  mark: {
    alignItems: "center",
    paddingVertical: 6,
  },
  choice: {
    flexDirection: "row",
    gap: 10,
    marginTop: 4,
  },
  cancel: {
    flex: 1,
    minHeight: 54,
    borderRadius: 14,
    borderWidth: 1,
    borderColor: brand.line,
    alignItems: "center",
    justifyContent: "center",
  },
  cancelText: {
    fontFamily: brandFonts.heading,
    fontSize: 17,
    color: brand.navy,
  },
  confirm: {
    flex: 1,
    minHeight: 54,
    borderRadius: 14,
    backgroundColor: brand.orange,
    alignItems: "center",
    justifyContent: "center",
  },
  confirmText: {
    fontFamily: brandFonts.heading,
    fontSize: 17,
    color: brand.navy,
  },
  problem: {
    fontFamily: brandFonts.text,
    fontSize: 15,
    lineHeight: 22,
    color: brand.danger,
    backgroundColor: brand.dangerSoft,
    padding: 14,
    borderRadius: 12,
  },
  notice: {
    fontFamily: brandFonts.text,
    fontSize: 15,
    lineHeight: 22,
    color: brand.warning,
    backgroundColor: brand.warningSoft,
    padding: 14,
    borderRadius: 12,
  },
});
