import { serverConfig } from "@rada/web-bff";

export function GET() {
  try {
    serverConfig();

    return Response.json(
      {
        status: "ready",
        checks: {
          configuration: true,
        },
      },
      {
        headers: {
          "Cache-Control": "no-store",
        },
      },
    );
  } catch {
    return Response.json(
      {
        status: "not_ready",
      },
      {
        status: 503,
        headers: {
          "Cache-Control": "no-store",
        },
      },
    );
  }
}
