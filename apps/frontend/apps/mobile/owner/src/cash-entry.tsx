import { ApiError } from "@rada/api-client";
import type { HesabuRowOut } from "@rada/contracts";
import { colors } from "@rada/design-tokens";
import { formatMoney, parseMoney } from "@rada/format";
import {
  useAppLocked,
  useNativeMutation,
  useNativeQuery,
  useRestartHold,
} from "@rada/native-runtime";
import { createCashReadGateway, createPaymentCommands, type RecordCash } from "@rada/payments";
import { NativeButton, NativeError, NativeLabel } from "@rada/ui-native";
import { useCallback, useEffect, useMemo, useState } from "react";
import {
  Alert,
  KeyboardAvoidingView,
  Modal,
  Platform,
  ScrollView,
  StyleSheet,
  Text,
  TextInput,
} from "react-native";
import { SafeAreaView } from "react-native-safe-area-context";

import { useOwnerSession } from "./context";

export function CashEntry({
  row,
  day,
  onClose,
}: {
  row: HesabuRowOut;
  day: string;
  onClose: () => void;
}) {
  const { http } = useOwnerSession();
  const locked = useAppLocked();
  const services = useMemo(
    () => ({
      cash: createCashReadGateway(http),
      commands: createPaymentCommands(http),
    }),
    [http],
  );
  const current = useNativeQuery(
    useCallback(
      (signal: AbortSignal) => services.cash.current(row.vehicle_id, day, signal),
      [services, row.vehicle_id, day],
    ),
  );
  useRestartHold();
  const mutation = useNativeMutation(
    useCallback((input: RecordCash) => services.commands.recordCash(input), [services]),
  );
  const [amount, setAmount] = useState("");
  const [note, setNote] = useState("");
  const [invalid, setInvalid] = useState(false);
  const requiresReload =
    mutation.error instanceof ApiError &&
    (mutation.error.status === 409 || mutation.error.outcome === "unknown");
  useEffect(() => {
    if (!current.loading && !current.error) {
      setAmount(current.data ? String(current.data.amount_cents / 100) : "");
      setNote(current.data?.note ?? "");
    }
  }, [current.data, current.loading, current.error]);
  const close = () => {
    if (mutation.pending) {
      return;
    }
    const initial = current.data ? String(current.data.amount_cents / 100) : "";
    if (amount === initial && note === (current.data?.note ?? "")) {
      onClose();

      return;
    }
    Alert.alert("Discard this cash entry?", "Your changes have not been saved.", [
      {
        text: "Keep editing",
        style: "cancel",
      },
      {
        text: "Discard",
        style: "destructive",
        onPress: onClose,
      },
    ]);
  };
  const save = () => {
    const cents = parseMoney(amount);
    if (cents === null) {
      setInvalid(true);

      return;
    }
    Alert.alert(
      `Save ${formatMoney(cents)} for ${row.plate}?`,
      `This replaces the cash total for operating day ${day}.`,
      [
        {
          text: "Cancel",
          style: "cancel",
        },
        {
          text: "Save total",
          onPress: () => {
            void mutation
              .run({
                vehicleId: row.vehicle_id,
                day,
                amountCents: cents,
                note,
                version: current.data?.version ?? null,
              })
              .then((result) => {
                if (result.ok) {
                  onClose();
                }
              });
          },
        },
      ],
    );
  };

  return (
    <Modal
      visible={!locked}
      animationType="slide"
      onRequestClose={close}
      presentationStyle="pageSheet"
    >
      <SafeAreaView style={styles.safe}>
        <KeyboardAvoidingView
          style={styles.safe}
          behavior={Platform.OS === "ios" ? "padding" : "height"}
        >
          <ScrollView contentContainerStyle={styles.form} keyboardShouldPersistTaps="handled">
            <Text style={styles.title}>Cash handed in · {row.plate}</Text>
            <Text style={styles.description}>
              Operating day {day}. Enter the total received for this day.
            </Text>
            <NativeError error={current.error} />
            <NativeError error={mutation.error} />
            {current.error || requiresReload ? (
              <NativeButton
                label="Reload current cash record"
                disabled={current.loading || mutation.pending}
                onPress={() => {
                  mutation.reset();
                  current.reload();
                }}
              />
            ) : null}
            <NativeLabel>Total cash, KSh</NativeLabel>
            <TextInput
              accessibilityLabel="Total cash in Kenya shillings"
              keyboardType="decimal-pad"
              value={amount}
              onChangeText={(value) => {
                setAmount(value);
                setInvalid(false);
              }}
              maxLength={15}
              editable={!current.loading && !mutation.pending && !requiresReload && !current.error}
              style={styles.input}
            />
            <NativeLabel>Note</NativeLabel>
            <TextInput
              accessibilityLabel="Cash entry note"
              value={note}
              onChangeText={setNote}
              maxLength={200}
              multiline
              editable={!mutation.pending}
              style={[styles.input, styles.note]}
            />
            {invalid ? (
              <Text accessibilityRole="alert" style={styles.error}>
                Enter a non-negative amount with at most two decimal places.
              </Text>
            ) : null}
            <NativeButton
              label={
                mutation.pending ? "Saving…" : current.loading ? "Loading…" : "Save cash total"
              }
              disabled={
                current.loading || Boolean(current.error) || mutation.pending || requiresReload
              }
              onPress={save}
            />
            <NativeButton label="Cancel" disabled={mutation.pending} onPress={close} />
          </ScrollView>
        </KeyboardAvoidingView>
      </SafeAreaView>
    </Modal>
  );
}
const styles = StyleSheet.create({
  safe: {
    flex: 1,
    backgroundColor: colors.ground,
  },
  form: {
    padding: 24,
    gap: 15,
  },
  title: {
    fontSize: 25,
    fontWeight: "700",
    color: colors.night,
  },
  description: {
    color: colors.muted,
    lineHeight: 22,
  },
  input: {
    minHeight: 52,
    borderWidth: 1,
    borderColor: colors.line,
    borderRadius: 12,
    padding: 14,
    fontSize: 17,
    backgroundColor: colors.card,
    color: colors.night,
  },
  note: {
    minHeight: 95,
    textAlignVertical: "top",
  },
  error: {
    color: colors.danger,
    lineHeight: 22,
  },
});
