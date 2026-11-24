import type { SessionTokens } from "./schemas";

export type { Me, PendingStaffLogin, SessionTokens, TokenPair } from "./schemas";

export interface Decoder<T> {
  parse(input: unknown): T;
}

export type ApiQuery = Readonly<Record<string, string | number | boolean | null | undefined>>;

export type HttpMethod = "GET" | "POST" | "PATCH" | "PUT" | "DELETE";

export interface ApiRequest {
  method?: HttpMethod;
  query?: ApiQuery;
  body?: unknown;
  signal?: AbortSignal;
  headers?: Readonly<Record<string, string>>;
  responseType?: "json" | "csv";
}

export interface ApiTransport {
  request<T>(path: string, decoder: Decoder<T>, request?: ApiRequest): Promise<T>;
}

export interface ApiPage<T> {
  items: T[];
  next_cursor: string | null;
}

export interface TokenVault {
  read(): Promise<unknown>;
  write(tokens: SessionTokens): Promise<void>;
  clear(): Promise<void>;
}
