export function GET() {
  return Response.json(
    {
      status: "ok",
      service: "office-web",
    },
    {
      headers: {
        "Cache-Control": "no-store",
      },
    },
  );
}
