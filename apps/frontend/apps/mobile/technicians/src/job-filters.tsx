import { brand } from "@rada/design-tokens";
import {
  INSTALL_JOB_STATUSES,
  type InstallJobStatus,
  JOB_DATE_CHOICES,
  type JobDateChoice,
} from "@rada/install";
import { Pressable, ScrollView, StyleSheet, Text, View } from "react-native";

const JOB_STATUS_LABELS: Record<InstallJobStatus, string> = {
  scheduled: "Scheduled",
  checks_running: "Checks running",
  live: "Live",
  returned: "Returned",
  cancelled: "Cancelled",
};

/** An unknown status, from an API newer than this app, shows as the API names it. */
export function jobStatusLabel(status: string): string {
  return (
    (JOB_STATUS_LABELS as Partial<Record<string, string>>)[status] ?? status.replaceAll("_", " ")
  );
}

const DATE_LABELS: Record<JobDateChoice, string> = {
  any: "Any date",
  today: "Today",
  week: "This week",
};

export type JobStatusChoice = InstallJobStatus | "all";

const STATUS_CHOICES: readonly JobStatusChoice[] = ["all", ...INSTALL_JOB_STATUSES];

const statusName = (choice: JobStatusChoice) =>
  choice === "all" ? "All statuses" : JOB_STATUS_LABELS[choice];

function Choices<T extends string>({
  label,
  options,
  value,
  name,
  onChange,
}: {
  label: string;
  options: readonly T[];
  value: T;
  name: (option: T) => string;
  onChange: (option: T) => void;
}) {
  return (
    <View accessibilityRole="radiogroup" accessibilityLabel={label} style={styles.group}>
      <Text style={styles.label}>{label}</Text>
      <ScrollView
        horizontal
        showsHorizontalScrollIndicator={false}
        contentContainerStyle={styles.chips}
      >
        {options.map((option) => {
          const chosen = option === value;

          return (
            <Pressable
              key={option}
              accessibilityRole="radio"
              accessibilityState={{ checked: chosen }}
              onPress={() => onChange(option)}
              style={[styles.chip, chosen && styles.chosen]}
            >
              <Text style={[styles.chipText, chosen && styles.chosenText]}>{name(option)}</Text>
            </Pressable>
          );
        })}
      </ScrollView>
    </View>
  );
}

export function JobFilters({
  status,
  date,
  onStatus,
  onDate,
}: {
  status: JobStatusChoice;
  date: JobDateChoice;
  onStatus: (status: JobStatusChoice) => void;
  onDate: (date: JobDateChoice) => void;
}) {
  return (
    <View style={styles.filters}>
      <Choices
        label="Status"
        options={STATUS_CHOICES}
        value={status}
        name={statusName}
        onChange={onStatus}
      />
      <Choices
        label="Scheduled"
        options={JOB_DATE_CHOICES}
        value={date}
        name={(choice) => DATE_LABELS[choice]}
        onChange={onDate}
      />
    </View>
  );
}
const styles = StyleSheet.create({
  filters: {
    gap: 8,
  },
  group: {
    gap: 4,
  },
  label: {
    color: brand.muted,
    fontSize: 11,
    fontWeight: "600",
    letterSpacing: 0.3,
    textTransform: "uppercase",
  },
  chips: {
    flexDirection: "row",
    gap: 6,
  },
  chip: {
    minHeight: 30,
    justifyContent: "center",
    paddingHorizontal: 10,
    borderRadius: 15,
    borderWidth: 1,
    borderColor: brand.line,
    backgroundColor: brand.paper,
  },
  chosen: {
    borderColor: brand.orange,
    backgroundColor: brand.orange,
  },
  chipText: {
    color: brand.navy,
    fontSize: 12,
    fontWeight: "600",
  },
  chosenText: {
    color: brand.navy,
  },
});
