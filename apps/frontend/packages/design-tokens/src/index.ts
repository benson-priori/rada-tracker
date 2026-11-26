export const colors = {
  night: "#0e1a24",
  ground: "#f3f5f4",
  card: "#ffffff",
  ink: "#0e1a24",
  muted: "#56626c",
  line: "#dde3e0",
  accent: "#ffc21a",
  green: "#19b36b",
  greenSoft: "#e2f4ea",
  warning: "#7a5200",
  warningSoft: "#fff3d1",
  danger: "#b42318",
  dangerSoft: "#fde8e6",
  info: "#1d4ed8",
} as const;

/** The Rada brand kit. The owner phone app uses it; the web apps and the fundi app keep `colors` until asked. */
export const brand = {
  navy: "#030e54",
  orange: "#ff6d00",
  cream: "#ffeedc",
  paper: "#ffffff",
  muted: "#4a5070",
  line: "#eadfd2",
  navySoft: "#e6e8f2",
  live: "#0f7a4a",
  liveSoft: "#dff3e9",
  danger: "#b42318",
  dangerSoft: "#fde8e6",
  warning: "#7a4100",
  warningSoft: "#fff0e0",
} as const;

export type BrandColor = keyof typeof brand;

/** Every text colour the owner app draws on each brand background. White never sits on orange. */
export const brandPairs: ReadonlyArray<{ text: BrandColor; on: BrandColor }> = [
  { text: "navy", on: "cream" },
  { text: "navy", on: "paper" },
  { text: "navy", on: "orange" },
  { text: "navy", on: "navySoft" },
  { text: "cream", on: "navy" },
  { text: "paper", on: "navy" },
  { text: "orange", on: "navy" },
  { text: "muted", on: "cream" },
  { text: "muted", on: "paper" },
  { text: "live", on: "liveSoft" },
  { text: "live", on: "paper" },
  { text: "danger", on: "dangerSoft" },
  { text: "danger", on: "paper" },
  { text: "warning", on: "warningSoft" },
];

/** Vehicle status marks on the map, chips and dots, from the prototype. Fills only: text keeps to `brandPairs`. */
export const statusColors = {
  live: "#0f7b45",
  stopped: brand.orange,
  offline: "#b3261e",
  unknown: "#b9bdd3",
} as const;

/** Lato, bundled: regular for text, bold for headings, the heaviest weight only for numbers. */
export const brandFonts = {
  text: "Lato_400Regular",
  heading: "Lato_700Bold",
  number: "Lato_900Black",
} as const;

/** iOS zooms into any field whose text is under 16 pt. */
export const MIN_INPUT_FONT_SIZE = 16;
