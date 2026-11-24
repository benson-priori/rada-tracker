import type { ListParams, Page } from "@rada/contracts";
import { colors } from "@rada/design-tokens";
import { useNativeQuery } from "@rada/native-runtime";
import { type ReactElement, useCallback, useRef, useState } from "react";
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
import { nextStep, pageRequest, type PageStep, pageSummary, settledSteps } from "./paging";

export function NativePagedList<T>({
  load,
  renderItem,
  rowKey,
  header,
  revision = 0,
  searchLabel,
  searchMaxLength = 100,
  pageSize = 100,
  emptyText = "No records to show.",
}: {
  load: (params: ListParams, signal: AbortSignal) => Promise<Page<T>>;
  renderItem: ListRenderItem<T>;
  rowKey: (row: T) => string;
  header?: ReactElement;
  revision?: number;
  searchLabel?: string;
  searchMaxLength?: number;
  pageSize?: number;
  emptyText?: string;
}) {
  const list = useRef<FlatList<T>>(null);
  const [draft, setDraft] = useState("");
  const [search, setSearch] = useState("");
  const [steps, setSteps] = useState<PageStep[]>([]);
  const query = useNativeQuery(
    useCallback(
      (signal: AbortSignal) => {
        void revision;

        return load(pageRequest(pageSize, search, steps), signal);
      },
      [load, pageSize, revision, search, steps],
    ),
  );
  const settled = query.data ? settledSteps(query.data, steps, pageSize) : null;
  if (settled) {
    setSteps(settled);
  }
  const next = query.data ? nextStep(query.data, steps, pageSize) : null;
  const go = (target: PageStep[]) => {
    setSteps(target);
    list.current?.scrollToOffset({ offset: 0, animated: false });
  };
  const submitSearch = () => {
    go([]);
    setSearch(draft.trim());
  };

  return (
    <FlatList
      ref={list}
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
                onSubmitEditing={submitSearch}
              />
              <NativeButton label="Search" onPress={submitSearch} />
            </View>
          ) : null}
          <NativeError error={query.error} />
        </View>
      }
      ListEmptyComponent={
        query.loading ? (
          <ActivityIndicator color={colors.night} />
        ) : (
          <Text style={styles.empty}>{emptyText}</Text>
        )
      }
      ListFooterComponent={
        <View style={styles.footer}>
          <NativeButton
            label="Previous"
            disabled={!steps.length || query.loading}
            onPress={() => go(steps.slice(0, -1))}
          />
          <Text style={styles.page} accessibilityLiveRegion="polite">
            {pageSummary(query.data, steps, pageSize)}
          </Text>
          <NativeButton
            label="Next"
            disabled={!next || query.loading}
            onPress={() => {
              if (next) {
                go([...steps, next]);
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
    flexShrink: 1,
    textAlign: "center",
    color: colors.muted,
    fontSize: 11,
  },
});
