import { contentSecurityPolicy, mapStyleOrigin } from "@rada/web-bff/csp";
import { type NextRequest, NextResponse } from "next/server";

const mapOrigin = mapStyleOrigin(process.env);

export function proxy(request: NextRequest) {
  const nonce = Buffer.from(crypto.randomUUID()).toString("base64");
  const dev = process.env.NODE_ENV === "development";
  const policy = contentSecurityPolicy({ nonce, dev, mapOrigin });
  const headers = new Headers(request.headers);
  headers.set("x-nonce", nonce);
  headers.set("Content-Security-Policy", policy);
  const response = NextResponse.next({
    request: {
      headers,
    },
  });
  response.headers.set("Content-Security-Policy", policy);
  if (!dev) {
    response.headers.set("Strict-Transport-Security", "max-age=31536000");
  }

  return response;
}

export const config = {
  matcher: ["/((?!api|_next/static|_next/image|favicon.ico).*)"],
};
