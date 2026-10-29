export function GET() {
  return Response.json(
    {
      status: "ok",
      service: "owner-web",
    },
    {
      headers: {
        "Cache-Control": "no-store",
      },
    },
  );
}
