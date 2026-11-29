/** The part of a query a screen needs to word what it shows in place of data it does not have. */
export interface ReadState {
  loading: boolean;
  missing: boolean;
  error: unknown;
}

export interface EmptyCopy {
  /** Said while the read is under way. */
  loading: string;
  /** Said when the API does not offer the read yet; `empty` when left out. */
  missing?: string | undefined;
  /** Said when the read arrived and there is nothing in it. */
  empty: string;
}

export const NOT_LOADED_TEXT = "Could not load this. Pull down to try again.";

/**
 * What a screen says where a read gave it nothing. A failed read is never "empty": its data is null because the
 * answer did not arrive, so "No vehicles in your fleet yet." would tell an owner something nobody knows. The error
 * banner beside it says what went wrong; this line only says the result is missing and what to do about it.
 */
export function emptyNote(read: ReadState, copy: EmptyCopy): string {
  if (read.loading) {
    return copy.loading;
  }
  if (read.missing) {
    return copy.missing ?? copy.empty;
  }

  return read.error !== null ? NOT_LOADED_TEXT : copy.empty;
}
