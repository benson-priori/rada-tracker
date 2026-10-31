import type { ListParams, Page } from "@rada/contracts";
import { colors } from "@rada/design-tokens";
import { useNativeQuery } from "@rada/native-runtime";
import { type ReactElement, useCallback, useState } from "react";
import {
  ActivityIndicator,
  FlatList,
  type ListRenderItem,
  StyleSheet,
  Text,
  TextInput,
  View,
} from "react-native";

import { NativeError } from "./auth";
import { NativeButton } from "./controls";

export function NativePagedList<T>({
  load,
  renderItem,
  rowKey,
  header,
  revision = 0,
  searchLabel,
  searchMaxLength = 100,
}: {
  load: (params: ListParams, signal: AbortSignal) => Promise<Page<T>>;
  renderItem: ListRenderItem<T>;
  rowKey: (row: T) => string;
  header?: ReactElement;
  revision?: number;
  searchLabel?: string;
  searchMaxLength?: number;
}) {
  const [draft, setDraft] = useState("");
  const [search, setSearch] = useState("");
  const [history, setHistory] = useState<string[]>([]);
  const cursor = history.at(-1);
  const query = useNativeQuery(
    useCallback(
      (signal: AbortSignal) => {
        void revision;

        return load(
          {
            limit: 100,
            ...(search ? { q: search } : {}),
            ...(cursor
              ? {
                  cursor,
                }
              : {}),
          },
          signal,
        );
      },
      [load, cursor, revision, search],
    ),
  );
  const next = query.data?.next_cursor;

  return (
    <FlatList
      data={query.data?.items ?? []}
      renderItem={renderItem}
      keyExtractor={rowKey}
      contentContainerStyle={styles.content}
      onRefresh={query.reload}
      refreshing={query.loading}
      ListHeaderComponent={
        <View style={styles.header}>
          {header}
          {searchLabel ? (
            <View>
              <TextInput
                style={styles.search}
                accessibilityLabel={searchLabel}
                placeholder={searchLabel}
                value={draft}
                onChangeText={setDraft}
                maxLength={searchMaxLength}
                autoCapitalize="characters"
                returnKeyType="search"
                onSubmitEditing={() => {
                  setHistory([]);
                  setSearch(draft.trim());
                }}
              />
              <NativeButton
                label="Search"
                onPress={() => {
                  setHistory([]);
                  setSearch(draft.trim());
                }}
              />
            </View>
          ) : null}
          <NativeError error={query.error} />
        </View>
      }
      ListEmptyComponent={
        query.loading ? (
          <ActivityIndicator color={colors.night} />
        ) : (
          <Text style={styles.empty}>No records to show.</Text>
        )
      }
      ListFooterComponent={
        <View style={styles.footer}>
          <NativeButton
            label="Previous"
            disabled={!history.length || query.loading}
            onPress={() => setHistory((value) => value.slice(0, -1))}
          />
          <Text style={styles.page}>
            {query.data?.bounded
              ? `${query.data.items.length} ${query.data.items.length === 1 ? "result" : "results"} shown`
              : `Page ${history.length + 1}`}
          </Text>
          <NativeButton
            label="Next"
            disabled={!next || query.loading}
            onPress={() => {
              if (next) {
                setHistory((value) => [...value, next]);
              }
            }}
          />
        </View>
      }
      initialNumToRender={10}
      maxToRenderPerBatch={10}
      windowSize={5}
    />
  );
}
const styles = StyleSheet.create({
  search: {
    minHeight: 44,
    padding: 12,
    borderWidth: 1,
    borderColor: colors.line,
    borderRadius: 8,
    color: colors.night,
    backgroundColor: "white",
  },
  content: {
    padding: 16,
    gap: 12,
    flexGrow: 1,
    backgroundColor: colors.ground,
  },
  header: {
    gap: 12,
  },
  empty: {
    padding: 25,
    textAlign: "center",
    color: colors.muted,
  },
  footer: {
    flexDirection: "row",
    justifyContent: "space-between",
    alignItems: "center",
    gap: 10,
    paddingVertical: 18,
  },
  page: {
    color: colors.muted,
    fontSize: 11,
  },
});
