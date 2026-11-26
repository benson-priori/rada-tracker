import type { ListParams, Page } from "@rada/contracts";
import { brand } from "@rada/design-tokens";
import { useNativeQuery } from "@rada/native-runtime";
import { type ReactElement, useCallback, useRef, useState } from "react";
import {
  ActivityIndicator,
  FlatList,
  type ListRenderItem,
  Pressable,
  ScrollView,
  StyleSheet,
  Text,
  TextInput,
  View,
} from "react-native";

import { NativeError } from "./auth";
import { NativeButton } from "./controls";
import { nextStep, pageRequest, type PageStep, settledSteps } from "./paging";

export function NativePagedList<T>({
  load,
  renderItem,
  rowKey,
  header,
  stickyTop,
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
  stickyTop?: ReactElement;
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

  const listEl = (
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
          <ActivityIndicator color={brand.navy} />
        ) : (
          <Text style={styles.empty}>{emptyText}</Text>
        )
      }
      ListFooterComponent={
        steps.length > 0 || next ? (
          <ScrollView
            horizontal
            showsHorizontalScrollIndicator={false}
            contentContainerStyle={styles.footer}
            accessibilityRole="toolbar"
            accessibilityLabel="Pages"
          >
            {Array.from({ length: steps.length + 1 }, (_, index) => {
              const active = index === steps.length;

              return (
                <Pressable
                  key={`page-${index}`}
                  accessibilityRole="button"
                  accessibilityLabel={`Page ${index + 1}`}
                  accessibilityState={{ selected: active }}
                  disabled={active || query.loading}
                  hitSlop={6}
                  onPress={() => go(steps.slice(0, index))}
                  style={[styles.pill, active ? styles.pillActive : styles.pillInactive]}
                />
              );
            })}
            {next ? (
              <Pressable
                accessibilityRole="button"
                accessibilityLabel={`Page ${steps.length + 2}`}
                disabled={query.loading}
                hitSlop={6}
                onPress={() => go([...steps, next])}
                style={[styles.pill, styles.pillInactive]}
              />
            ) : null}
          </ScrollView>
        ) : undefined
      }
      initialNumToRender={10}
      maxToRenderPerBatch={10}
      windowSize={5}
    />
  );

  if (stickyTop) {
    return (
      <View style={styles.root}>
        {stickyTop}
        {listEl}
      </View>
    );
  }

  return listEl;
}
const styles = StyleSheet.create({
  root: {
    flex: 1,
    backgroundColor: brand.cream,
  },
  search: {
    minHeight: 42,
    paddingHorizontal: 12,
    borderWidth: 1,
    borderColor: brand.line,
    borderRadius: 12,
    color: brand.navy,
    backgroundColor: brand.paper,
    fontSize: 14,
  },
  content: {
    padding: 12,
    gap: 8,
    flexGrow: 1,
    backgroundColor: brand.cream,
  },
  header: {
    gap: 8,
  },
  empty: {
    padding: 20,
    textAlign: "center",
    color: brand.muted,
    fontSize: 13,
  },
  footer: {
    flexGrow: 1,
    flexDirection: "row",
    justifyContent: "center",
    alignItems: "center",
    gap: 8,
    paddingVertical: 14,
  },
  pill: {
    height: 8,
    borderRadius: 4,
  },
  pillActive: {
    width: 28,
    backgroundColor: brand.navy,
  },
  pillInactive: {
    width: 14,
    backgroundColor: brand.navySoft,
  },
});
