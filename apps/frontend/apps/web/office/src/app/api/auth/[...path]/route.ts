import { handleAuth } from "@rada/web-bff";

export const runtime = "nodejs";

export const dynamic = "force-dynamic";

export function GET(request: Request) {
  return handleAuth(request, "office");
}

export function POST(request: Request) {
  return handleAuth(request, "office");
}
