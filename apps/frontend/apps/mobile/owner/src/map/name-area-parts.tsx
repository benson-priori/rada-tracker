import { brand, brandFonts } from "@rada/design-tokens";
import type { NativeSession } from "@rada/native-runtime";
import { Pressable, StyleSheet, Text, TextInput, View } from "react-native";

import { PinEntry } from "../auth/pin-entry";
import { AuthSheet, LinkButton } from "../auth/ui";
import { look } from "./parts";

const NAME_MAX = 60;

export interface Choice<T> {
  label: string;
  value: T;
}

export function Choices<T>({
  label,
  options,
  value,
  onChange,
}: {
  label: string;
  options: readonly Choice<T>[];
  value: T | undefined;
  onChange: (value: T) => void;
}) {
  return (
    <View style={styles.group} accessibilityRole="radiogroup" accessibilityLabel={label}>
      <Text style={styles.label}>{label}</Text>
      <View style={[look.chips, styles.wrap]}>
        {options.map((option) => {
          const chosen = option.value === value;

          return (
            <Pressable
              key={option.label}
              accessibilityRole="radio"
              accessibilityState={{ checked: chosen }}
              hitSlop={5}
              onPress={() => onChange(option.value)}
              style={[look.chip, chosen && look.chipOn]}
            >
              <Text style={look.chipText}>{option.label}</Text>
            </Pressable>
          );
        })}
      </View>
    </View>
  );
}

export function NameField({
  label,
  value,
  onChange,
}: {
  label: string;
  value: string;
  onChange: (value: string) => void;
}) {
  return (
    <View style={styles.group}>
      <Text style={styles.label}>{label}</Text>
      <TextInput
        accessibilityLabel={label}
        style={styles.input}
        autoCapitalize="words"
        autoCorrect={false}
        maxLength={NAME_MAX}
        value={value}
        onChangeText={onChange}
        returnKeyType="done"
      />
    </View>
  );
}

/** The PIN, checked by the server, before a place changes for everyone in the fleet. */
export function PinSheet({
  session,
  visible,
  onChecked,
  onDismiss,
  onNoPin,
}: {
  session: NativeSession;
  visible: boolean;
  onChecked: () => void;
  onDismiss: () => void;
  onNoPin: () => void;
}) {
  return (
    <AuthSheet visible={visible} onDismiss={onDismiss}>
      <PinEntry
        session={session}
        email={null}
        heading="Enter your PIN"
        lead="Places change for the whole fleet, so Rada checks it is you."
        onSignedIn={onChecked}
        onForgot={onNoPin}
        onNoPin={onNoPin}
      />
      <LinkButton label="Cancel" onPress={onDismiss} />
    </AuthSheet>
  );
}

const styles = StyleSheet.create({
  group: {
    gap: 6,
  },
  label: {
    color: brand.navy,
    fontFamily: brandFonts.heading,
    fontSize: 14,
  },
  wrap: {
    flexWrap: "wrap",
  },
  input: {
    minHeight: 48,
    borderWidth: 1,
    borderColor: brand.line,
    borderRadius: 12,
    paddingHorizontal: 14,
    fontFamily: brandFonts.text,
    fontSize: 17,
    color: brand.navy,
    backgroundColor: brand.paper,
  },
});
