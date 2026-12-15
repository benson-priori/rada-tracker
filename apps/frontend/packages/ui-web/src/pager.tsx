"use client";

import {
  DEFAULT_PAGE_SIZE,
  type Page,
  PAGE_SIZES,
  pageCount,
  pageLinks,
  pageRange,
} from "@rada/contracts";
import { ChevronLeft, ChevronRight } from "lucide-react";
import { useCallback, useState } from "react";

import { Button } from "./index";

/**
 * How a list reaches its pages. `numbered`: the API gives a total, so any page opens directly. `keyset`: the API gives
 * only the next page's cursor, so a page opens once it has been reached. `window`: the API sends the whole list, which
 * stays small, so its rows are paged here.
 */
export type Paging = "window" | "numbered" | "keyset";

export function usePager(paging: Paging, initialSize: number = DEFAULT_PAGE_SIZE) {
  const [size, setSize] = useState(initialSize);
  const [page, setPage] = useState(1);
  const [cursors, setCursors] = useState<string[]>([]);
  const [lastKnown, setLastKnown] = useState(1);

  const restart = useCallback(() => {
    setPage(1);
    setCursors([]);
  }, []);
  const resize = useCallback(
    (next: number) => {
      setSize(next);
      restart();
    },
    [restart],
  );

  /** What one loaded page shows. Called while rendering, so a list that shrank moves to its new last page. */
  function settle<T>(data: Page<T> | null) {
    const rows = data?.items ?? [];
    const reached = data ? lastPage(data) : lastKnown;
    if (reached !== lastKnown) {
      setLastKnown(reached);
    }
    if (data && page > reached) {
      setPage(reached);
    }

    return {
      rows: paging === "window" ? rows.slice((page - 1) * size, page * size) : rows,
      last: reached,
      summary: summary(data),
      goTo: (target: number) => {
        if (paging === "keyset" && target === cursors.length + 2 && data?.next_cursor) {
          setCursors([...cursors, data.next_cursor]);
        }
        setPage(target);
      },
    };
  }

  function lastPage<T>(data: Page<T>) {
    if (paging === "keyset") {
      return Math.max(cursors.length + 1, page + (data.next_cursor ? 1 : 0));
    }

    return pageCount(data.total ?? data.items.length, size);
  }

  function summary<T>(data: Page<T> | null) {
    if (paging === "keyset") {
      return `Page ${page}`;
    }

    return data ? pageRange(page, size, data.total ?? data.items.length) : "";
  }

  return {
    size,
    page,
    limit: size,
    offset: paging === "numbered" ? (page - 1) * size : 0,
    cursor: paging === "keyset" ? cursors[page - 2] : undefined,
    restart,
    resize,
    settle,
  };
}

export function Pager({
  label,
  page,
  last,
  size,
  busy = false,
  onPage,
  onSize,
}: {
  label: string;
  page: number;
  last: number;
  size: number;
  busy?: boolean;
  onPage: (page: number) => void;
  onSize: (size: number) => void;
}) {
  return (
    <nav className="pager" aria-label={`${label} pages`}>
      <label className="pager-size">
        Rows per page
        <select
          value={size}
          disabled={busy}
          onChange={(event) => onSize(Number(event.target.value))}
        >
          {PAGE_SIZES.map((choice) => (
            <option key={choice} value={choice}>
              {choice}
            </option>
          ))}
        </select>
      </label>
      <div className="pager-pages">
        <Button
          className="ghost"
          aria-label="Previous page"
          disabled={busy || page <= 1}
          onClick={() => onPage(page - 1)}
        >
          <ChevronLeft size={16} aria-hidden="true" />
        </Button>
        {pageLinks(page, last).map((link, index) =>
          link === "gap" ? (
            <span key={`gap-${index}`} className="pager-gap" aria-hidden="true">
              …
            </span>
          ) : (
            <Button
              key={link}
              className={link === page ? "pager-page" : "pager-page ghost"}
              aria-label={`Page ${link}`}
              aria-current={link === page ? "page" : undefined}
              disabled={busy}
              onClick={() => onPage(link)}
            >
              {link}
            </Button>
          ),
        )}
        <Button
          className="ghost"
          aria-label="Next page"
          disabled={busy || page >= last}
          onClick={() => onPage(page + 1)}
        >
          <ChevronRight size={16} aria-hidden="true" />
        </Button>
      </div>
    </nav>
  );
}
