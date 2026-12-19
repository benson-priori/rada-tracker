import type { FleetVehicleStatus } from "@rada/contracts";
import { brand, brandFonts } from "@rada/design-tokens";
import {
  filterLabel,
  FLEET_FILTERS,
  FLEET_SORTS,
  type FleetFilter,
  type FleetSort,
  fleetView,
  parseFleetFilter,
  sortFleet,
  sortLabel,
} from "@rada/fleet";
import { onDay } from "@rada/format";
import { NativeError } from "@rada/ui-native";
import { useRoute } from "@react-navigation/native";
import { useCallback, useEffect, useMemo, useState } from "react";
import { FlatList, Pressable, ScrollView, StyleSheet, Text, TextInput, View } from "react-native";

import { DayBar } from "../days/day-bar";
import { useDays } from "../days/use-days";
import { useOperationQuery, useTrackingServices } from "../map/data";
import { emptyNote } from "../map/empty-note";
import { useOpen } from "../map/open";
import { look, Note, ScreenHeader, VehicleRow } from "../map/parts";
import { followTarget, vehicleTarget } from "../map/routes";
import { fleetEmptyText } from "./empty";

/** Every vehicle with its status; opened from a Home status count, it starts on that status. */
export function FleetScreen() {
  const services = useTrackingServices();
  const open = useOpen();
  const asked = parseFleetFilter(
    (useRoute().params as { status?: unknown } | undefined)?.status ?? "all",
  );
  const [filter, setFilter] = useState<FleetFilter>(asked);
  const [query, setQuery] = useState("");
  const [sort, setSort] = useState<FleetSort>("km");
  useEffect(() => {
    setFilter(asked);
    setQuery("");
  }, [asked]);
  const { day, span, bounds, choose, isToday } = useDays("reports");
  const when = onDay(day, bounds.today);
  const status = useOperationQuery(
    "liveStatus",
    useCallback((signal: AbortSignal) => services.live.status(signal), [services]),
  );
  const summary = useOperationQuery(
    "daySummary",
    useCallback(
      (signal: AbortSignal) => services.trips.daySummary(day, undefined, signal),
      [services, day],
    ),
  );
  const items = useMemo(() => status.data?.items ?? [], [status.data]);
  const view = useMemo(() => fleetView(items, filter, query), [items, filter, query]);
  const days = summary.data?.vehicles;
  const rows = useMemo(() => sortFleet(view.rows, days, sort), [view.rows, days, sort]);
  const render = useCallback(
    ({ item }: { item: FleetVehicleStatus }) => (
      <VehicleRow
        vehicle={item}
        day={days?.find((vehicle) => vehicle.vehicle_id === item.vehicle_id)}
        when={when}
        onPress={() => open(vehicleTarget(item.vehicle_id, isToday ? undefined : day))}
        onTrack={() => open(followTarget(item.vehicle_id))}
      />
    ),
    [days, when, open, isToday, day],
  );

  return (
    <View style={styles.root}>
      <ScreenHeader title="Fleet" subtitle={status.data ? `${items.length} vehicles` : "Vehicles"}>
        <TextInput
          style={styles.search}
          accessibilityLabel="Search by plate"
          placeholder="Search by plate"
          placeholderTextColor={brand.muted}
          value={query}
          onChangeText={setQuery}
          maxLength={16}
          autoCapitalize="characters"
          autoCorrect={false}
          returnKeyType="search"
        />
        <ScrollView
          horizontal
          showsHorizontalScrollIndicator={false}
          contentContainerStyle={look.chips}
          accessibilityRole="toolbar"
          accessibilityLabel="Filter vehicles"
        >
          {FLEET_FILTERS.map((each) => (
            <Pressable
              key={each}
              accessibilityRole="button"
              accessibilityState={{ selected: filter === each }}
              onPress={() => setFilter(each)}
              style={[look.chip, filter === each ? look.chipOn : null]}
            >
              <Text style={look.chipText}>
                {filterLabel(each)} {status.data ? view.counts[each] : ""}
              </Text>
            </Pressable>
          ))}
        </ScrollView>
        <View style={styles.sortRow}>
          <Text style={styles.sortLabel}>Sort by</Text>
          <ScrollView
            horizontal
            showsHorizontalScrollIndicator={false}
            contentContainerStyle={look.chips}
            accessibilityRole="radiogroup"
            accessibilityLabel="Sort vehicles"
          >
            {FLEET_SORTS.map((each) => (
              <Pressable
                key={each}
                accessibilityRole="radio"
                accessibilityState={{ checked: sort === each }}
                onPress={() => setSort(each)}
                style={[look.chip, sort === each ? look.chipOn : null]}
              >
                <Text style={look.chipText}>{sortLabel(each)}</Text>
              </Pressable>
            ))}
          </ScrollView>
        </View>
      </ScreenHeader>
      <FlatList
        data={rows}
        keyExtractor={(item) => item.vehicle_id}
        renderItem={render}
        contentContainerStyle={look.screen}
        onRefresh={() => {
          status.reload();
          summary.reload();
        }}
        refreshing={status.loading}
        ListHeaderComponent={
          <View style={styles.head}>
            <DayBar span={span} bounds={bounds} onChange={choose} />
            <NativeError error={status.error} />
            <NativeError error={summary.error} />
          </View>
        }
        ListEmptyComponent={
          <Note>
            {emptyNote(status, {
              loading: "Loading vehicles…",
              missing: "Vehicle status is not available yet.",
              empty: fleetEmptyText(filter, query, items.length),
            })}
          </Note>
        }
      />
    </View>
  );
}

const styles = StyleSheet.create({
  root: {
    flex: 1,
    backgroundColor: brand.cream,
  },
  head: {
    gap: 8,
  },
  sortRow: {
    flexDirection: "row",
    alignItems: "center",
    gap: 8,
  },
  sortLabel: {
    color: brand.muted,
    fontFamily: brandFonts.text,
    fontSize: 13,
  },
  search: {
    minHeight: 38,
    paddingHorizontal: 12,
    borderRadius: 12,
    borderWidth: 1,
    borderColor: brand.line,
    backgroundColor: brand.cream,
    color: brand.navy,
    fontFamily: brandFonts.text,
    fontSize: 14,
  },
});
