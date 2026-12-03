import { handleMapStyle } from "@rada/web-bff/map-style";

export function GET() {
  return handleMapStyle(process.env);
}
