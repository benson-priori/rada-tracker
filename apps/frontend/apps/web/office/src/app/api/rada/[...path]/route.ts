import { handleApi } from "@rada/web-bff";

export const runtime = "nodejs";

export const dynamic = "force-dynamic";

export function GET(request: Request) {
  return handleApi(request, "office");
}

export function POST(request: Request) {
  return handleApi(request, "office");
}

export function PATCH(request: Request) {
  return handleApi(request, "office");
}

export function PUT(request: Request) {
  return handleApi(request, "office");
}

export function DELETE(request: Request) {
  return handleApi(request, "office");
}
