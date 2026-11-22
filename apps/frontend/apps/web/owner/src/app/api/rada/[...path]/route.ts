import { handleApi } from "@rada/web-bff";

export const runtime = "nodejs";

export const dynamic = "force-dynamic";

export function GET(request: Request) {
  return handleApi(request, "owner");
}

export function POST(request: Request) {
  return handleApi(request, "owner");
}

export function PATCH(request: Request) {
  return handleApi(request, "owner");
}

export function PUT(request: Request) {
  return handleApi(request, "owner");
}

export function DELETE(request: Request) {
  return handleApi(request, "owner");
}
