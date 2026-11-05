"use client";

import type { ListParams, Page } from "@rada/contracts";
import {
  type FormEvent,
  type ReactNode,
  useCallback,
  useEffect,
  useId,
  useRef,
  useState,
} from "react";

import { readableError, useResource } from "./hooks";
import { Button, EmptyState, Notice, Panel, Spinner } from "./index";
import { Pager, type Paging, usePager } from "./pager";

export interface Column<T> {
  key: string;
  label: string;
  cell: (row: T) => ReactNode;
}

const NO_ROWS = {
  title: "Nothing here yet",
  detail: "Records matching your selection will appear here.",
};

export function DataTable<T>({
  rows,
  columns,
  rowKey,
  empty = NO_ROWS,
}: {
  rows: readonly T[];
  columns: readonly Column<T>[];
  rowKey: (row: T) => string;
  empty?: { title: string; detail: string };
}) {
  if (!rows.length) {
    return <EmptyState title={empty.title} detail={empty.detail} />;
  }

  return (
    <div className="table-scroll">
      <table className="rada-table">
        <thead>
          <tr>
            {columns.map((column) => (
              <th key={column.key} scope="col">
                {column.label}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => (
            <tr key={rowKey(row)}>
              {columns.map((column) => (
                <td key={column.key}>{column.cell(row)}</td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function ErrorNotice({
  error,
  retry,
}: {
  error: unknown;
  retry?: (() => void) | undefined;
}) {
  const readable = readableError(error);

  return (
    <Notice tone="error">
      <div>
        {readable.message}
        {readable.reference ? (
          <small className="reference">Reference: {readable.reference}</small>
        ) : null}
      </div>
      {retry ? (
        <Button className="ghost" onClick={retry}>
          Try again
        </Button>
      ) : null}
    </Notice>
  );
}

export function Records<T>({
  title,
  load,
  columns,
  rowKey,
  search = true,
  revision = 0,
  searchMaxLength = 100,
  searchPlaceholder = "Search…",
  toolbar,
  paging = "window",
  pageSize,
  note,
}: {
  title: string;
  load: (params: ListParams, signal: AbortSignal) => Promise<Page<T>>;
  columns: readonly Column<T>[];
  rowKey: (row: T) => string;
  search?: boolean;
  revision?: number;
  searchMaxLength?: number;
  searchPlaceholder?: string;
  toolbar?: ReactNode;
  paging?: Paging;
  pageSize?: number;
  note?: string;
}) {
  const [query, setQuery] = useState("");
  const [draft, setDraft] = useState("");
  const pager = usePager(paging, pageSize);
  const { limit, offset, cursor } = pager;
  const loader = useCallback(
    (signal: AbortSignal) => {
      void revision;

      return load(
        {
          limit,
          ...(offset
            ? {
                offset,
              }
            : {}),
          ...(cursor
            ? {
                cursor,
              }
            : {}),
          ...(query
            ? {
                q: query,
              }
            : {}),
        },
        signal,
      );
    },
    [load, limit, offset, cursor, query, revision],
  );
  const resource = useResource(loader);
  const view = pager.settle(resource.data);
  const submit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    pager.restart();
    setQuery(draft.trim());
  };

  return (
    <Panel>
      <div className="panel-heading">
        <div>
          <h2>{title}</h2>
          <span>
            {note ??
              (resource.data?.bounded
                ? `Up to ${resource.data.limit} results · refine your search for more`
                : "Showing one page at a time")}
          </span>
        </div>
        <div className="panel-tools">
          {toolbar}
          {search ? (
            <form className="search-form" onSubmit={submit}>
              <input
                aria-label={`Search ${title}`}
                placeholder={searchPlaceholder}
                maxLength={searchMaxLength}
                value={draft}
                onChange={(event) => setDraft(event.target.value)}
              />
              <Button className="ghost" type="submit">
                Search
              </Button>
            </form>
          ) : (
            <Button className="ghost" onClick={resource.reload}>
              Refresh
            </Button>
          )}
        </div>
      </div>
      {resource.loading ? (
        <div className="loading-area">
          <Spinner />
        </div>
      ) : resource.error ? (
        <ErrorNotice error={resource.error} retry={resource.reload} />
      ) : (
        <DataTable rows={view.rows} columns={columns} rowKey={rowKey} />
      )}
      <footer className="table-footer">
        <span>{view.summary}</span>
        <Pager
          label={title}
          page={pager.page}
          last={view.last}
          size={pager.size}
          busy={resource.loading}
          onPage={view.goTo}
          onSize={pager.resize}
        />
      </footer>
    </Panel>
  );
}

export function Modal({
  title,
  children,
  onClose,
  closeDisabled = false,
  wide = false,
}: {
  title: string;
  children: ReactNode;
  onClose: () => void;
  closeDisabled?: boolean;
  wide?: boolean;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  const titleId = useId();
  useEffect(() => {
    const dialog = ref.current;
    dialog?.showModal();

    return () => dialog?.close();
  }, []);

  return (
    <dialog
      ref={ref}
      className={wide ? "rada-dialog wide" : "rada-dialog"}
      aria-labelledby={titleId}
      onCancel={(event) => {
        event.preventDefault();
        if (!closeDisabled) {
          onClose();
        }
      }}
    >
      <header>
        <h2 id={titleId}>{title}</h2>
        <Button
          className="ghost rada-dialog-close"
          onClick={onClose}
          aria-label="Close dialog"
          disabled={closeDisabled}
        >
          ×
        </Button>
      </header>
      <div className="rada-dialog-body">{children}</div>
    </dialog>
  );
}
