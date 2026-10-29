"use client";

import { useCallback, useEffect, useId, useRef, useState, type FormEvent, type ReactNode } from "react";
import type { ListParams, Page } from "@rada/contracts";
import { Button, EmptyState, Notice, Panel, Spinner } from "./index";
import { readableError, useResource } from "./hooks";
export interface Column<T> {
  key: string;
  label: string;
  cell: (row: T) => ReactNode;
}
export function DataTable<T>({
  rows,
  columns,
  rowKey
}: {
  rows: readonly T[];
  columns: readonly Column<T>[];
  rowKey: (row: T) => string;
}) {
  return <div className="table-scroll">
  <table className="rada-table">
    <thead>
      <tr>
        {columns.map(column => <th key={column.key} scope="col">
          {column.label}
        </th>)}
      </tr>
    </thead>
    <tbody>
      {rows.map(row => <tr key={rowKey(row)}>
        {columns.map(column => <td key={column.key}>
          {column.cell(row)}
        </td>)}
      </tr>)}
    </tbody>
  </table>
</div>;
}
export function ErrorNotice({
  error,
  retry
}: {
  error: unknown;
  retry?: (() => void) | undefined;
}) {
  const readable = readableError(error);
  return <Notice tone="error">
  <div>
    {readable.message}
    {readable.reference ? <small className="reference">Reference: {readable.reference}
    </small> : null}
  </div>
  {retry ? <Button className="ghost" onClick={retry}>Try again</Button> : null}
</Notice>;
}
export function Records<T>({
  title,
  load,
  columns,
  rowKey,
  search = true,
  revision = 0
}: {
  title: string;
  load: (params: ListParams, signal: AbortSignal) => Promise<Page<T>>;
  columns: readonly Column<T>[];
  rowKey: (row: T) => string;
  search?: boolean;
  revision?: number;
}) {
  const [query, setQuery] = useState("");
  const [draft, setDraft] = useState("");
  const [cursors, setCursors] = useState<string[]>([]);
  const cursor = cursors.at(-1);
  const loader = useCallback((signal: AbortSignal) => load({
    limit: 25,
    ...(cursor ? {
      cursor
    } : {}),
    ...(query ? {
      q: query
    } : {})
  }, signal), [load, cursor, query, revision]);
  const resource = useResource(loader);
  const submit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setCursors([]);
    setQuery(draft.trim());
  };
  const next = resource.data?.next_cursor;
  return <Panel>
  <div className="panel-heading">
    <div>
      <h2>
        {title}
      </h2>
      <span>Showing one page at a time</span>
    </div>
    {search ? <form className="search-form" onSubmit={submit}>
      <input aria-label={`Search ${title}`} placeholder="Search…" maxLength={100} value={draft} onChange={event => setDraft(event.target.value)} />
      <Button className="ghost" type="submit">Search</Button>
    </form> : <Button className="ghost" onClick={resource.reload}>Refresh</Button>}
  </div>
    {resource.loading ? <div className="loading-area">
    <Spinner />
  </div> : resource.error ? <ErrorNotice error={resource.error} retry={resource.reload} /> : resource.data?.items.length ? <DataTable rows={resource.data.items} columns={columns} rowKey={rowKey} /> : <EmptyState title="Nothing here yet" detail="Records matching your selection will appear here." />}
    <footer className="table-footer">
    <span>Page {cursors.length + 1}
    </span>
    <div>
      <Button className="ghost" disabled={!cursors.length || resource.loading} onClick={() => setCursors(value => value.slice(0, -1))}>← Previous</Button>
      <Button className="ghost" disabled={!next || resource.loading} onClick={() => {
          if (next) setCursors(value => [...value, next]);
        }}>Next →</Button>
    </div>
  </footer>
  </Panel>;
}
export function Modal({
  title,
  children,
  onClose
}: {
  title: string;
  children: ReactNode;
  onClose: () => void;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  const titleId = useId();
  useEffect(() => {
    const dialog = ref.current;
    dialog?.showModal();
    return () => dialog?.close();
  }, []);
  return <dialog ref={ref} className="rada-dialog" aria-labelledby={titleId} onCancel={event => {
    event.preventDefault();
    onClose();
  }}>
    <header>
    <h2 id={titleId}>
      {title}
    </h2>
    <Button className="ghost" onClick={onClose} aria-label="Close dialog">×</Button>
  </header>
  {children}
  </dialog>;
}
