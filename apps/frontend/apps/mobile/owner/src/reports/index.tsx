import type { FleetDayOut, Page } from "@rada/contracts";
import { brand, brandFonts } from "@rada/design-tokens";
import {
  addDays,
  type DaySpan,
  formatDate,
  formatDistance,
  formatMoney,
  spanDays,
  spanEnding,
} from "@rada/format";
import { useNativeQuery } from "@rada/native-runtime";
import { createReportsGateway } from "@rada/reports";
import { DownloadIcon, NativeError, RefreshIcon } from "@rada/ui-native";
import { useIsFocused } from "@react-navigation/native";
import { File, Paths } from "expo-file-system";
import * as Print from "expo-print";
import * as Sharing from "expo-sharing";
import { type ComponentRef, useCallback, useMemo, useRef, useState } from "react";
import {
  ActivityIndicator,
  Modal,
  Pressable,
  RefreshControl,
  ScrollView,
  StyleSheet,
  Text,
  View,
} from "react-native";
import { SafeAreaView } from "react-native-safe-area-context";
import { captureRef } from "react-native-view-shot";

import { useOwnerSession } from "../context";
import { DayBar } from "../days/day-bar";
import { useDays } from "../days/use-days";
import { MetricCard } from "../map/parts";
import { ReportBadgeIcon } from "../navigation/icons";

type Period = "today" | "yesterday" | "week" | "month";
type MethodFilter = "all" | "cash" | "mpesa";

const WEEK = 7;
const MONTH = 30;
const PDF_ROWS = 35;
/** Days listed before "Show older days", so a range of years does not draw thousands of rows at once. */
const LOG_ROWS = 60;

/** The week on the chart for a single day: weeks counted back from today, so moving inside one keeps it still. */
function weekEnd(day: string, today: string): string {
  const back = spanDays({ from: day, to: today }) - 1;

  return addDays(today, -WEEK * Math.floor(back / WEEK));
}

function buildCsv(rows: readonly FleetDayOut[]): string {
  const header = "Date,Trips,Distance (km),M-Pesa (KES),Cash (KES),Total (KES)";
  const lines = rows.map((row) => {
    const mpesa = ((row.taken_cents ?? 0) / 100).toFixed(2);
    const cash = ((row.cash_cents ?? 0) / 100).toFixed(2);
    const total = (((row.taken_cents ?? 0) + (row.cash_cents ?? 0)) / 100).toFixed(2);
    const km = (row.km_m / 1000).toFixed(1);

    return `${row.day},${row.trips},${km},${mpesa},${cash},${total}`;
  });

  return [header, ...lines].join("\n");
}

function pdfEscape(text: string): string {
  return text.replace(/\\/g, "\\\\").replace(/\(/g, "\\(").replace(/\)/g, "\\)");
}

function buildMinimalPdf(
  label: string,
  totals: { total: number; cash: number; mpesa: number; trips: number; kmM: number },
  rows: readonly FleetDayOut[],
): string {
  const lines = [
    "RADA FLEET COLLECTION SUMMARY",
    `Period: ${label}`,
    "",
    `Total Collected: ${formatMoney(totals.total)}   M-Pesa: ${formatMoney(totals.mpesa)}   Cash: ${formatMoney(totals.cash)}`,
    `Trips: ${totals.trips}   Distance: ${formatDistance(totals.kmM)}`,
    "",
    "Date         Trips   Distance    M-Pesa       Cash         Total",
    "--------------------------------------------------------------------",
    ...rows.slice(0, PDF_ROWS).map((r) => {
      const tot = (r.taken_cents ?? 0) + (r.cash_cents ?? 0);

      return `${r.day}   ${String(r.trips).padEnd(5)}   ${formatDistance(r.km_m).padEnd(9)}   ${formatMoney(r.taken_cents ?? 0).padEnd(10)}   ${formatMoney(r.cash_cents ?? 0).padEnd(10)}   ${formatMoney(tot)}`;
    }),
    ...(rows.length > PDF_ROWS ? [`and ${rows.length - PDF_ROWS} earlier days, not listed`] : []),
  ];
  const ops = [
    "BT",
    "/F1 11 Tf",
    "48 760 Td",
    "15 TL",
    ...lines.map((line, i) => `${i === 0 ? "" : "T* "}(${pdfEscape(line)}) Tj`),
    "ET",
  ].join("\n");
  const objs = [
    "1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n",
    "2 0 obj\n<< /Type /Pages /Kids [3 0 R] /Count 1 >>\nendobj\n",
    "3 0 obj\n<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>\nendobj\n",
    `4 0 obj\n<< /Length ${ops.length} >>\nstream\n${ops}\nendstream\nendobj\n`,
    "5 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Courier >>\nendobj\n",
  ];
  let out = "%PDF-1.4\n";
  const offsets: number[] = [];
  for (const obj of objs) {
    offsets.push(out.length);
    out += obj;
  }
  const xrefPos = out.length;
  out += `xref\n0 ${objs.length + 1}\n0000000000 65535 f \n`;
  for (const off of offsets) {
    out += `${String(off).padStart(10, "0")} 00000 n \n`;
  }
  out += `trailer\n<< /Size ${objs.length + 1} /Root 1 0 R >>\nstartxref\n${xrefPos}\n%%EOF\n`;

  return out;
}

function buildPdfHtml(
  label: string,
  totals: { total: number; cash: number; mpesa: number; trips: number; kmM: number },
  rows: readonly FleetDayOut[],
): string {
  const rowHtml = rows
    .map(
      (r) =>
        `<tr><td>${r.day}</td><td>${r.trips}</td><td>${formatDistance(r.km_m)}</td><td>${formatMoney(r.taken_cents ?? 0)}</td><td>${formatMoney(r.cash_cents ?? 0)}</td><td>${formatMoney((r.taken_cents ?? 0) + (r.cash_cents ?? 0))}</td></tr>`,
    )
    .join("");

  return `<!doctype html><html><head><meta charset="utf-8"><title>Rada Fleet Collection Summary - ${label}</title><style>body{font-family:sans-serif;padding:24px;color:#030e54}h1{margin:0 0 4px}table{width:100%;border-collapse:collapse;margin-top:16px}th,td{border-bottom:1px solid #eadfd2;padding:8px;text-align:left;font-size:13px}</style></head><body><h1>Rada Fleet Collection Summary</h1><p>${label}</p><p><strong>Total:</strong> ${formatMoney(totals.total)} | <strong>M-Pesa:</strong> ${formatMoney(totals.mpesa)} | <strong>Cash:</strong> ${formatMoney(totals.cash)} | <strong>Trips:</strong> ${totals.trips} | <strong>Distance:</strong> ${formatDistance(totals.kmM)}</p><table><thead><tr><th>Date</th><th>Trips</th><th>Distance</th><th>M-Pesa</th><th>Cash</th><th>Total</th></tr></thead><tbody>${rowHtml}</tbody></table></body></html>`;
}

export function ReportsScreen() {
  const { http, demo } = useOwnerSession();
  const gateway = useMemo(() => createReportsGateway(http), [http]);
  const { span, bounds, choose } = useDays("reports");
  const [isRange, setIsRange] = useState(false);
  const [logRows, setLogRows] = useState(LOG_ROWS);
  const [methodFilter, setMethodFilter] = useState<MethodFilter>("all");
  const [exportOpen, setExportOpen] = useState(false);
  const [exportBusy, setExportBusy] = useState(false);
  const [exportNote, setExportNote] = useState<string | null>(null);
  const summaryCardRef = useRef<ComponentRef<typeof View>>(null);

  const { today } = bounds;
  const fetchTo = isRange ? span.to : weekEnd(span.to, today);
  const fetchDays = isRange ? spanDays(span) : WEEK;
  const presets: Record<Period, DaySpan> = {
    today: spanEnding(today, 1, bounds),
    yesterday: spanEnding(addDays(today, -1), 1, bounds),
    week: spanEnding(today, WEEK, bounds),
    month: spanEnding(today, MONTH, bounds),
  };
  const isPreset = (key: Period) =>
    isRange === (key === "week" || key === "month") &&
    presets[key].from === span.from &&
    presets[key].to === span.to;

  const focused = useIsFocused();
  const query = useNativeQuery<Page<FleetDayOut>>(
    useCallback(
      (signal: AbortSignal) => gateway.list({ days: fetchDays, to: fetchTo }, signal),
      [gateway, fetchDays, fetchTo],
    ),
    { paused: !focused },
  );

  const allDays = useMemo<readonly FleetDayOut[]>(
    () =>
      (query.data?.items ?? []).filter(
        (item) => item.day <= today && (bounds.first === null || item.day >= bounds.first),
      ),
    [query.data, bounds.first, today],
  );

  const newestFirst = useMemo<readonly FleetDayOut[]>(() => [...allDays].reverse(), [allDays]);

  const activeSingleDay = useMemo<FleetDayOut | null>(
    () => allDays.find((item) => item.day === span.to) ?? null,
    [allDays, span.to],
  );

  const activeRows = useMemo<readonly FleetDayOut[]>(() => {
    if (!isRange) {
      return activeSingleDay ? [activeSingleDay] : [];
    }

    return allDays;
  }, [isRange, activeSingleDay, allDays]);

  const totals = useMemo(() => {
    const mpesa = activeRows.reduce((sum, item) => sum + (item.taken_cents ?? 0), 0);
    const cash = activeRows.reduce((sum, item) => sum + (item.cash_cents ?? 0), 0);
    const trips = activeRows.reduce((sum, item) => sum + item.trips, 0);
    const kmM = activeRows.reduce((sum, item) => sum + item.km_m, 0);
    const tripKmM = activeRows.reduce((sum, item) => sum + item.trip_km_m, 0);
    const total = mpesa + cash;
    const cashPct = total > 0 ? Math.round((cash / total) * 100) : 0;
    const mpesaPct = total > 0 ? 100 - cashPct : 0;
    const avgKm = trips > 0 ? (tripKmM / 1000 / trips).toFixed(1) : "0.0";

    return { mpesa, cash, total, trips, kmM, cashPct, mpesaPct, avgKm };
  }, [activeRows]);

  const trendDays = useMemo(() => allDays.slice(-7), [allDays]);
  const maxTrendTotal = useMemo(
    () => Math.max(1, ...trendDays.map((item) => (item.taken_cents ?? 0) + (item.cash_cents ?? 0))),
    [trendDays],
  );

  const periodLabel = isRange ? `${span.from} – ${span.to}` : formatDate(span.to);
  const showDays = (next: DaySpan, asRange: boolean) => {
    setIsRange(asRange);
    setLogRows(LOG_ROWS);
    choose(next);
  };
  const showDay = (day: string) => showDays({ from: day, to: day }, false);

  const shareExport = async (kind: "csv" | "pdf" | "image") => {
    setExportBusy(true);
    setExportNote(null);
    try {
      const available = await Sharing.isAvailableAsync();
      if (!available) {
        setExportNote("Sharing is not available on this device.");

        return;
      }
      const slug = periodLabel.replace(/[^a-zA-Z0-9_-]+/g, "-").toLowerCase();
      if (kind === "csv") {
        let csv = buildCsv(newestFirst);
        let filename = `rada-report-${slug}.csv`;
        if (!demo && activeRows.length > 0) {
          const exported = await gateway
            .exportTrips({ to: span.to, days: spanDays(span) })
            .catch(() => null);
          if (exported?.csv) {
            csv = exported.csv;
            filename = exported.filename || filename;
          }
        }
        const file = new File(Paths.cache, filename);
        file.create({ overwrite: true });
        await file.write(csv);
        await Sharing.shareAsync(file.uri, {
          mimeType: "text/csv",
          UTI: "public.comma-separated-values-text",
          dialogTitle: "Export CSV Report",
        });
      } else if (kind === "pdf") {
        let uri: string;
        try {
          const html = buildPdfHtml(periodLabel, totals, newestFirst);
          const printed = await Print.printToFileAsync({ html });
          uri = printed.uri;
        } catch {
          const pdfBytes = buildMinimalPdf(periodLabel, totals, newestFirst);
          const file = new File(Paths.cache, `rada-report-${slug}.pdf`);
          file.create({ overwrite: true });
          await file.write(pdfBytes);
          uri = file.uri;
        }
        await Sharing.shareAsync(uri, {
          mimeType: "application/pdf",
          UTI: "com.adobe.pdf",
          dialogTitle: "Export PDF Report",
        });
      } else {
        if (!summaryCardRef.current) {
          setExportNote("Summary card is not ready yet.");

          return;
        }
        const uri = await captureRef(summaryCardRef, { format: "png", quality: 1 });
        await Sharing.shareAsync(uri, {
          mimeType: "image/png",
          UTI: "public.png",
          dialogTitle: "Share Summary Image",
        });
      }
      setExportNote("Report exported.");
    } catch {
      setExportNote("Could not export report.");
    } finally {
      setExportBusy(false);
    }
  };

  return (
    <View style={styles.safe}>
      <SafeAreaView style={styles.stickyHeaderWrap} edges={["top", "left", "right"]}>
        <View style={styles.stickyHeader}>
          <Pressable
            accessibilityRole="button"
            accessibilityLabel="Export report"
            onPress={() => {
              setExportNote(null);
              setExportOpen(true);
            }}
            style={styles.headerBtn}
          >
            <DownloadIcon color={brand.navy} size={15} />
          </Pressable>
          <Text accessibilityRole="header" style={styles.stickyTitle}>
            Daily Reports
          </Text>
          <Pressable
            accessibilityRole="button"
            accessibilityLabel="Refresh reports"
            disabled={query.loading}
            onPress={query.reload}
            style={[styles.headerBtn, query.loading && styles.disabled]}
          >
            <RefreshIcon color={brand.navy} size={15} />
          </Pressable>
        </View>

        <View style={styles.stickyFilters}>
          <View style={styles.segmented}>
            {(
              [
                ["today", "Today"],
                ["yesterday", "Yesterday"],
                ["week", "7 Days"],
                ["month", "Month"],
              ] as const
            ).map(([key, label]) => (
              <Pressable
                key={key}
                accessibilityRole="button"
                onPress={() => showDays(presets[key], key === "week" || key === "month")}
                style={[styles.segBtn, isPreset(key) && styles.segBtnActive]}
              >
                <Text style={[styles.segText, isPreset(key) && styles.segTextActive]}>{label}</Text>
              </Pressable>
            ))}
          </View>

          <DayBar
            span={span}
            bounds={bounds}
            range={isRange}
            onChange={(next) => showDays(next, isRange)}
          />
        </View>
      </SafeAreaView>

      <ScrollView
        contentContainerStyle={styles.content}
        refreshControl={<RefreshControl refreshing={query.loading} onRefresh={query.reload} />}
      >
        {demo ? <Text style={styles.muted}>SAMPLE DATA · changes stay in this session</Text> : null}

        <NativeError error={query.error} />
        {query.loading && !allDays.length ? (
          <ActivityIndicator color={brand.navy} />
        ) : (
          <>
            <View style={styles.kpiGrid}>
              <MetricCard
                label="Collected"
                value={formatMoney(totals.total)}
                sub={`${totals.mpesaPct}% M-Pesa`}
                icon={<ReportBadgeIcon kind="collected" />}
              />
              <MetricCard
                label="Cash"
                value={formatMoney(totals.cash)}
                sub={`${totals.cashPct}% cash`}
                icon={<ReportBadgeIcon kind="cash" />}
              />
              <MetricCard
                label="Trips"
                value={String(totals.trips)}
                sub="completed"
                icon={<ReportBadgeIcon kind="trips" />}
              />
              <MetricCard
                label="Distance"
                value={formatDistance(totals.kmM)}
                sub={`${totals.avgKm} km/trip`}
                icon={<ReportBadgeIcon kind="distance" />}
              />
            </View>

            <View style={styles.card}>
              <View style={styles.cardHead}>
                <Text style={styles.cardLabel}>COLLECTION BREAKDOWN</Text>
                <Text style={styles.cardHeadValue}>{formatMoney(totals.total)}</Text>
              </View>
              <View style={styles.progressTrack}>
                <View style={[styles.progressCash, { flex: Math.max(totals.cashPct, 0) }]} />
                <View style={[styles.progressMpesa, { flex: Math.max(totals.mpesaPct, 0) }]} />
              </View>
              <View style={styles.legendRow}>
                <View style={styles.legendItem}>
                  <View style={[styles.legendDot, { backgroundColor: brand.orange }]} />
                  <View style={styles.legendBody}>
                    <Text style={styles.muted}>Cash</Text>
                    <Text style={styles.legendVal}>
                      {formatMoney(totals.cash)} ({totals.cashPct}%)
                    </Text>
                  </View>
                </View>
                <View style={styles.legendItem}>
                  <View style={[styles.legendDot, { backgroundColor: brand.navy }]} />
                  <View style={styles.legendBody}>
                    <Text style={styles.muted}>M-Pesa</Text>
                    <Text style={styles.legendVal}>
                      {formatMoney(totals.mpesa)} ({totals.mpesaPct}%)
                    </Text>
                  </View>
                </View>
              </View>
            </View>

            {trendDays.length ? (
              <View style={styles.card}>
                <View style={styles.cardHead}>
                  <Text style={styles.cardLabel}>7-DAY COLLECTIONS TREND</Text>
                  <Text style={styles.muted}>Tap bar</Text>
                </View>
                {activeSingleDay ? (
                  <Text style={styles.trendSummary}>
                    {formatDate(activeSingleDay.day)}:{" "}
                    {formatMoney(
                      (activeSingleDay.taken_cents ?? 0) + (activeSingleDay.cash_cents ?? 0),
                    )}{" "}
                    · {activeSingleDay.trips} trips · {formatDistance(activeSingleDay.km_m)}
                  </Text>
                ) : null}
                <View style={styles.bars}>
                  {trendDays.map((item) => {
                    const mpesaVal = item.taken_cents ?? 0;
                    const cashVal = item.cash_cents ?? 0;
                    const dayTotal = mpesaVal + cashVal;
                    const barHeight =
                      dayTotal > 0 ? Math.max(12, Math.round((dayTotal / maxTrendTotal) * 76)) : 6;
                    const selected = activeSingleDay?.day === item.day;

                    return (
                      <Pressable
                        key={item.day}
                        accessibilityRole="button"
                        onPress={() => showDay(item.day)}
                        style={styles.barCol}
                      >
                        <View style={styles.barWrap}>
                          <View
                            style={[
                              styles.barFill,
                              { height: barHeight },
                              dayTotal === 0 && styles.barEmpty,
                              selected && styles.barSelected,
                            ]}
                          >
                            {dayTotal > 0 ? (
                              <>
                                <View style={{ flex: mpesaVal, backgroundColor: brand.navy }} />
                                <View style={{ flex: cashVal, backgroundColor: brand.orange }} />
                              </>
                            ) : null}
                          </View>
                        </View>
                        <Text style={[styles.barDay, selected && styles.barDaySelected]}>
                          {item.day.slice(8, 10)}
                        </Text>
                      </Pressable>
                    );
                  })}
                </View>
              </View>
            ) : null}

            <View style={styles.logHeader}>
              <Text style={styles.cardLabel}>DAILY LOGS</Text>
              <View style={styles.filterPills}>
                {(["all", "cash", "mpesa"] as const).map((mode) => (
                  <Pressable
                    key={mode}
                    accessibilityRole="button"
                    onPress={() => setMethodFilter(mode)}
                    style={[styles.filterPill, methodFilter === mode && styles.filterPillActive]}
                  >
                    <Text
                      style={[
                        styles.filterPillText,
                        methodFilter === mode && styles.filterPillTextActive,
                      ]}
                    >
                      {mode === "all" ? "All" : mode === "cash" ? "Cash" : "M-Pesa"}
                    </Text>
                  </Pressable>
                ))}
              </View>
            </View>

            <View style={styles.logCard}>
              {newestFirst.length ? (
                newestFirst.slice(0, logRows).map((item, idx) => {
                  const amount =
                    methodFilter === "cash"
                      ? (item.cash_cents ?? 0)
                      : methodFilter === "mpesa"
                        ? (item.taken_cents ?? 0)
                        : (item.cash_cents ?? 0) + (item.taken_cents ?? 0);
                  const isZero = amount === 0;

                  return (
                    <Pressable
                      key={item.day}
                      accessibilityRole="button"
                      onPress={() => showDay(item.day)}
                      style={[
                        styles.logRow,
                        idx % 2 === 1 && styles.logRowAlt,
                        idx < newestFirst.length - 1 && styles.logRowBorder,
                      ]}
                    >
                      <View style={styles.logBody}>
                        <Text style={styles.logTitle}>{formatDate(item.day)}</Text>
                        <Text style={styles.muted}>
                          {item.trips} trips · {formatDistance(item.km_m)}
                        </Text>
                      </View>
                      <Text style={isZero ? styles.logAmountZero : styles.logAmount}>
                        {formatMoney(amount)}
                      </Text>
                    </Pressable>
                  );
                })
              ) : (
                <Text style={[styles.muted, styles.logEmpty]}>No operating days recorded yet.</Text>
              )}
            </View>
            {newestFirst.length > logRows ? (
              <Pressable
                accessibilityRole="button"
                onPress={() => setLogRows((rows) => rows + LOG_ROWS)}
                style={styles.more}
              >
                <Text style={styles.moreText}>
                  Show older days ({newestFirst.length - logRows} more)
                </Text>
              </Pressable>
            ) : null}
          </>
        )}
      </ScrollView>

      <Modal
        transparent
        visible={exportOpen}
        animationType="slide"
        onRequestClose={() => setExportOpen(false)}
      >
        <View style={styles.modalBg}>
          <View style={styles.sheet}>
            <View style={styles.sheetHead}>
              <Text style={styles.sheetTitle}>Export Report</Text>
              <Pressable
                accessibilityRole="button"
                onPress={() => setExportOpen(false)}
                style={styles.closeBtn}
              >
                <Text style={styles.closeText}>✕</Text>
              </Pressable>
            </View>

            <View ref={summaryCardRef} collapsable={false} style={styles.summaryBox}>
              <View style={styles.summaryTop}>
                <Text style={styles.summaryBrand}>RADA FLEET COLLECTION SUMMARY</Text>
                <Text style={styles.summaryPeriod}>{periodLabel}</Text>
              </View>

              <View style={styles.summaryGroup}>
                <Text style={styles.summaryGroupTitle}>COLLECTIONS</Text>
                <View style={styles.summaryRow}>
                  <View style={styles.summaryItem}>
                    <Text style={styles.muted}>Total</Text>
                    <Text style={styles.summaryTotal}>{formatMoney(totals.total)}</Text>
                  </View>
                  <View style={styles.summaryItem}>
                    <Text style={styles.muted}>M-Pesa</Text>
                    <Text style={styles.summaryVal}>{formatMoney(totals.mpesa)}</Text>
                  </View>
                  <View style={styles.summaryItem}>
                    <Text style={styles.muted}>Cash</Text>
                    <Text style={[styles.summaryVal, { color: brand.orange }]}>
                      {formatMoney(totals.cash)}
                    </Text>
                  </View>
                </View>
              </View>

              <View style={styles.summaryGroup}>
                <Text style={styles.summaryGroupTitle}>ACTIVITY</Text>
                <View style={styles.summaryRow}>
                  <View style={styles.summaryItem}>
                    <Text style={styles.muted}>Trips</Text>
                    <Text style={styles.summaryVal}>{totals.trips}</Text>
                  </View>
                  <View style={styles.summaryItem}>
                    <Text style={styles.muted}>Distance</Text>
                    <Text style={styles.summaryVal}>{formatDistance(totals.kmM)}</Text>
                  </View>
                  <View style={styles.summaryItem}>
                    <Text style={styles.muted}>Avg / Trip</Text>
                    <Text style={styles.summaryVal}>{totals.avgKm} km</Text>
                  </View>
                </View>
              </View>
            </View>

            {exportNote ? <Text style={styles.exportNote}>{exportNote}</Text> : null}
            <Pressable
              accessibilityRole="button"
              disabled={exportBusy}
              onPress={() => void shareExport("image")}
              style={styles.exportPrimary}
            >
              <Text style={styles.exportPrimaryText}>Share Summary Image</Text>
            </Pressable>
            <Pressable
              accessibilityRole="button"
              disabled={exportBusy}
              onPress={() => void shareExport("pdf")}
              style={styles.exportSecondary}
            >
              <Text style={styles.exportSecondaryText}>Download PDF Statement</Text>
            </Pressable>
            <Pressable
              accessibilityRole="button"
              disabled={exportBusy}
              onPress={() => void shareExport("csv")}
              style={styles.exportSecondary}
            >
              <Text style={styles.exportSecondaryText}>Download CSV Spreadsheet</Text>
            </Pressable>
          </View>
        </View>
      </Modal>
    </View>
  );
}

const styles = StyleSheet.create({
  safe: { flex: 1, backgroundColor: brand.cream },
  stickyHeaderWrap: {
    backgroundColor: brand.paper,
    borderBottomWidth: 1,
    borderBottomColor: brand.line,
  },
  stickyHeader: {
    height: 48,
    paddingHorizontal: 14,
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
  },
  stickyFilters: {
    paddingHorizontal: 12,
    paddingBottom: 10,
    gap: 8,
  },
  stickyTitle: { color: brand.navy, fontFamily: brandFonts.heading, fontSize: 17 },
  headerBtn: {
    width: 32,
    height: 32,
    borderRadius: 16,
    borderWidth: 1,
    borderColor: brand.line,
    backgroundColor: brand.cream,
    alignItems: "center",
    justifyContent: "center",
  },
  disabled: { opacity: 0.45 },
  content: { padding: 12, gap: 10, paddingBottom: 24 },
  muted: { color: brand.muted, fontFamily: brandFonts.text, fontSize: 12 },
  segmented: {
    flexDirection: "row",
    gap: 4,
    padding: 4,
    borderRadius: 14,
    backgroundColor: brand.line,
  },
  segBtn: {
    flex: 1,
    paddingVertical: 6,
    borderRadius: 10,
    alignItems: "center",
  },
  segBtnActive: { backgroundColor: brand.paper },
  segText: { color: brand.muted, fontFamily: brandFonts.heading, fontSize: 12 },
  segTextActive: { color: brand.navy },
  more: {
    alignItems: "center",
    paddingVertical: 12,
    borderRadius: 14,
    borderWidth: 1,
    borderColor: brand.line,
    backgroundColor: brand.paper,
  },
  moreText: { color: brand.navy, fontFamily: brandFonts.heading, fontSize: 13 },
  kpiGrid: { flexDirection: "row", flexWrap: "wrap", gap: 8 },
  card: {
    backgroundColor: brand.paper,
    borderRadius: 16,
    borderWidth: 1,
    borderColor: brand.line,
    padding: 12,
    gap: 8,
  },
  cardHead: { flexDirection: "row", alignItems: "center", justifyContent: "space-between" },
  cardLabel: {
    color: brand.muted,
    fontFamily: brandFonts.heading,
    fontSize: 11,
    letterSpacing: 0.5,
  },
  cardHeadValue: { color: brand.navy, fontFamily: brandFonts.heading, fontSize: 12 },
  progressTrack: {
    height: 10,
    borderRadius: 5,
    backgroundColor: brand.cream,
    flexDirection: "row",
    overflow: "hidden",
    gap: 2,
  },
  progressCash: { height: "100%", backgroundColor: brand.orange, borderRadius: 4 },
  progressMpesa: { height: "100%", backgroundColor: brand.navy, borderRadius: 4 },
  legendRow: { flexDirection: "row", gap: 12, paddingTop: 4 },
  legendItem: { flex: 1, flexDirection: "row", alignItems: "center", gap: 8 },
  legendDot: { width: 9, height: 9, borderRadius: 5 },
  legendBody: { flex: 1 },
  legendVal: { color: brand.navy, fontFamily: brandFonts.heading, fontSize: 12 },
  trendSummary: { color: brand.navy, fontFamily: brandFonts.heading, fontSize: 12 },
  bars: { height: 100, flexDirection: "row", alignItems: "flex-end", gap: 8, paddingTop: 8 },
  barCol: { flex: 1, alignItems: "center", justifyContent: "flex-end", gap: 4 },
  barWrap: { height: 78, width: "100%", maxWidth: 26, justifyContent: "flex-end" },
  barFill: {
    width: "100%",
    borderRadius: 7,
    overflow: "hidden",
    opacity: 0.45,
  },
  barEmpty: { backgroundColor: brand.line, opacity: 0.6 },
  barSelected: { opacity: 1 },
  barDay: { color: brand.muted, fontFamily: brandFonts.heading, fontSize: 11 },
  barDaySelected: { color: brand.navy },
  logHeader: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
    paddingHorizontal: 2,
  },
  filterPills: {
    flexDirection: "row",
    gap: 4,
    padding: 3,
    borderRadius: 10,
    backgroundColor: brand.line,
  },
  filterPill: { paddingHorizontal: 10, paddingVertical: 4, borderRadius: 8 },
  filterPillActive: { backgroundColor: brand.paper },
  filterPillText: { color: brand.muted, fontFamily: brandFonts.heading, fontSize: 11 },
  filterPillTextActive: { color: brand.navy },
  logCard: {
    backgroundColor: brand.paper,
    borderRadius: 16,
    borderWidth: 1,
    borderColor: brand.line,
    overflow: "hidden",
  },
  logEmpty: { padding: 12 },
  logRow: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
    paddingVertical: 7,
    paddingHorizontal: 12,
  },
  logRowAlt: { backgroundColor: "#FFFBF6" },
  logRowBorder: { borderBottomWidth: StyleSheet.hairlineWidth, borderBottomColor: brand.line },
  logBody: { flex: 1, gap: 2 },
  logTitle: { color: brand.navy, fontFamily: brandFonts.heading, fontSize: 13 },
  logAmount: { color: brand.navy, fontFamily: brandFonts.heading, fontSize: 14 },
  logAmountZero: { color: brand.muted, fontFamily: brandFonts.text, fontSize: 13 },
  modalBg: {
    flex: 1,
    justifyContent: "flex-end",
    backgroundColor: "rgba(3, 14, 84, 0.45)",
  },
  sheet: {
    backgroundColor: brand.paper,
    borderTopLeftRadius: 24,
    borderTopRightRadius: 24,
    padding: 18,
    gap: 10,
  },
  sheetHead: { flexDirection: "row", alignItems: "center", justifyContent: "space-between" },
  sheetTitle: { color: brand.navy, fontFamily: brandFonts.heading, fontSize: 17 },
  closeBtn: {
    width: 30,
    height: 30,
    borderRadius: 15,
    backgroundColor: brand.cream,
    alignItems: "center",
    justifyContent: "center",
  },
  closeText: { color: brand.navy, fontSize: 14, fontWeight: "700" },
  summaryBox: {
    gap: 10,
    padding: 14,
    borderRadius: 14,
    backgroundColor: brand.cream,
    borderWidth: 1,
    borderColor: brand.line,
  },
  summaryTop: {
    gap: 2,
    paddingBottom: 8,
    borderBottomWidth: 1,
    borderBottomColor: brand.line,
  },
  summaryBrand: {
    color: brand.navy,
    fontFamily: brandFonts.number,
    fontSize: 13,
    letterSpacing: 0.4,
  },
  summaryPeriod: { color: brand.muted, fontFamily: brandFonts.heading, fontSize: 12 },
  summaryGroup: { gap: 4 },
  summaryGroupTitle: {
    color: brand.muted,
    fontFamily: brandFonts.heading,
    fontSize: 10,
    letterSpacing: 0.5,
  },
  summaryRow: { flexDirection: "row", gap: 10 },
  summaryItem: { flex: 1, gap: 1 },
  summaryTotal: { color: brand.navy, fontFamily: brandFonts.number, fontSize: 14 },
  summaryVal: { color: brand.navy, fontFamily: brandFonts.heading, fontSize: 13 },
  exportNote: { color: brand.live, fontFamily: brandFonts.heading, fontSize: 12 },
  exportPrimary: {
    minHeight: 42,
    borderRadius: 14,
    backgroundColor: brand.orange,
    alignItems: "center",
    justifyContent: "center",
  },
  exportPrimaryText: { color: brand.navy, fontFamily: brandFonts.heading, fontSize: 13 },
  exportSecondary: {
    minHeight: 42,
    borderRadius: 14,
    backgroundColor: brand.navySoft,
    alignItems: "center",
    justifyContent: "center",
  },
  exportSecondaryText: { color: brand.navy, fontFamily: brandFonts.heading, fontSize: 13 },
});
