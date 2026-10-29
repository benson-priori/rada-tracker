import { useCallback, useState, type ReactElement } from "react";
import { ActivityIndicator, FlatList, StyleSheet, Text, View, type ListRenderItem } from "react-native";
import type { ListParams, Page } from "@rada/contracts";
import { useNativeQuery } from "@rada/native-runtime";
import { colors } from "@rada/design-tokens";
import { NativeButton } from "./controls";
import { NativeError } from "./auth";
export function NativePagedList<T>({
  load,
  renderItem,
  rowKey,
  header,
  revision = 0
}: {
  load: (params: ListParams, signal: AbortSignal) => Promise<Page<T>>;
  renderItem: ListRenderItem<T>;
  rowKey: (row: T) => string;
  header?: ReactElement;
  revision?: number;
}) {
  const [history, setHistory] = useState<string[]>([]);
  const cursor = history.at(-1);
  const query = useNativeQuery(useCallback((signal: AbortSignal) => load({
    limit: 25,
    ...(cursor ? {
      cursor
    } : {})
  }, signal), [load, cursor, revision]));
  const next = query.data?.next_cursor;
  return <FlatList data={query.data?.items ?? []} renderItem={renderItem} keyExtractor={rowKey} contentContainerStyle={styles.content} onRefresh={query.reload} refreshing={query.loading} ListHeaderComponent={<View style={styles.header}>
  {header}
  <NativeError error={query.error} />
</View>} ListEmptyComponent={query.loading ? <ActivityIndicator color={colors.night} /> : <Text style={styles.empty}>No records to show.</Text>} ListFooterComponent={<View style={styles.footer}>
  <NativeButton label="Previous" disabled={!history.length || query.loading} onPress={() => setHistory(value => value.slice(0, -1))} />
  <Text style={styles.page}>Page {history.length + 1}
  </Text>
  <NativeButton label="Next" disabled={!next || query.loading} onPress={() => {
      if (next) setHistory(value => [...value, next]);
    }} />
</View>} initialNumToRender={10} maxToRenderPerBatch={10} windowSize={5} />;
}
const styles = StyleSheet.create({
  content: {
    padding: 16,
    gap: 12,
    flexGrow: 1,
    backgroundColor: colors.ground
  },
  header: {
    gap: 12
  },
  empty: {
    padding: 25,
    textAlign: "center",
    color: colors.muted
  },
  footer: {
    flexDirection: "row",
    justifyContent: "space-between",
    alignItems: "center",
    gap: 10,
    paddingVertical: 18
  },
  page: {
    color: colors.muted,
    fontSize: 11
  }
});
