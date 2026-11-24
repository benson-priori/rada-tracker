import type { FleetVehicleStatus } from "@rada/contracts";
import { brand, brandFonts, MIN_INPUT_FONT_SIZE } from "@rada/design-tokens";
import {
  filterLabel,
  FLEET_FILTERS,
  type FleetFilter,
  fleetView,
  parseFleetFilter,
} from "@rada/fleet";
import { NativeError } from "@rada/ui-native";
import { useRoute } from "@react-navigation/native";
import { useCallback, useEffect, useMemo, useState } from "react";
import { FlatList, Pressable, StyleSheet, Text, TextInput, View } from "react-native";

import { today, useOperationQuery, useTrackingServices } from "../map/data";
import { useOpen } from "../map/open";
import { look, Note, VehicleRow } from "../map/parts";
import { vehicleTarget } from "../map/routes";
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
  useEffect(() => {
    setFilter(asked);
    setQuery("");
  }, [asked]);
  const day = useMemo(today, []);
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
  const render = useCallback(
    ({ item }: { item: FleetVehicleStatus }) => (
      <VehicleRow
        vehicle={item}
        day={days?.find((vehicle) => vehicle.vehicle_id === item.vehicle_id)}
        onPress={() => open(vehicleTarget(item.vehicle_id))}
      />
    ),
    [days, open],
  );

  return (
    <FlatList
      data={view.rows}
      keyExtractor={(item) => item.vehicle_id}
      renderItem={render}
      contentContainerStyle={look.screen}
      onRefresh={() => {
        status.reload();
        summary.reload();
      }}
      refreshing={status.loading}
      ListHeaderComponent={
        <View style={styles.header}>
          <Text style={look.eyebrow}>Your fleet</Text>
          <Text style={look.title}>{status.data ? `${items.length} vehicles` : "Vehicles"}</Text>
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
          <View style={look.chips} accessibilityRole="toolbar" accessibilityLabel="Filter vehicles">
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
          </View>
          <NativeError error={status.error} />
        </View>
      }
      ListEmptyComponent={
        <Note>
          {status.loading
            ? "Loading vehicles…"
            : status.missing
              ? "Vehicle status is not available yet."
              : fleetEmptyText(filter, query, items.length)}
        </Note>
      }
    />
  );
}

const styles = StyleSheet.create({
  header: {
    gap: 10,
    marginBottom: 4,
  },
  search: {
    minHeight: 48,
    paddingHorizontal: 14,
    borderRadius: 14,
    borderWidth: 1,
    borderColor: brand.line,
    backgroundColor: brand.paper,
    color: brand.navy,
    fontFamily: brandFonts.text,
    fontSize: MIN_INPUT_FONT_SIZE,
  },
});
