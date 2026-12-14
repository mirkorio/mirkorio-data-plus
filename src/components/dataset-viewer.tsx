"use client";

import { FormEvent, useEffect, useState } from "react";
import { getDatasetPage } from "@/lib/api";
import type { DatasetPage } from "@/lib/types";

const PAGE_SIZE = 50;

export default function DatasetViewer({
  analysisId, rowCount, dateColumns = [],
}: {
  analysisId: string; rowCount: number; dateColumns?: string[];
}) {
  const [isOpen, setIsOpen] = useState(false);
  const [pageNumber, setPageNumber] = useState(1);
  const [page, setPage] = useState<DatasetPage | null>(null);
  const [pageInput, setPageInput] = useState("1");
  const [error, setError] = useState("");
  const [isLoading, setIsLoading] = useState(false);
  const [retry, setRetry] = useState(0);

  useEffect(() => {
    if (!isOpen) return;
    let active = true;
    setPage(null);
    setError("");
    setIsLoading(true);
    getDatasetPage(analysisId, pageNumber, PAGE_SIZE)
      .then((result) => {
        if (active) {
          setPage(result);
          setPageInput(String(result.page));
        }
      })
      .catch((caught: unknown) => {
        if (active) setError(caught instanceof Error ? caught.message : "The worksheet could not be loaded.");
      })
      .finally(() => { if (active) setIsLoading(false); });
    return () => { active = false; };
  }, [analysisId, isOpen, pageNumber, retry]);

  const firstRow = page ? (page.page - 1) * page.page_size + 1 : 0;
  const lastRow = page ? Math.min(page.page * page.page_size, page.total_rows) : 0;

  function goToPage(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const nextPage = Number(pageInput);
    if (page && Number.isInteger(nextPage) && nextPage >= 1 && nextPage <= page.total_pages) {
      setPageNumber(nextPage);
    }
  }

  return <details className="preview-details dataset-viewer" onToggle={(event) => setIsOpen(event.currentTarget.open)}>
    <summary>View all {rowCount.toLocaleString()} worksheet rows</summary>
    {isOpen && <>
      <p className="dataset-help">This shows the original uploaded data. For XLSX files, it is the first worksheet used for analysis.</p>
      {isLoading && <p className="dataset-status" role="status">Loading worksheet rows...</p>}
      {error && <div className="notice notice-error" role="alert">{error}
        <button className="button button-secondary" type="button" onClick={() => setRetry((value) => value + 1)}>Retry</button>
      </div>}
      {page && <div className="table-scroll dataset-table-scroll">
        <table aria-busy={isLoading}>
          <caption className="visually-hidden">Uploaded worksheet data, page {page.page} of {page.total_pages}</caption>
          <thead><tr>{page.columns.map((column) => <th scope="col" key={column}>{column}</th>)}</tr></thead>
          <tbody>{page.rows.map((row, rowIndex) => <tr key={firstRow + rowIndex}>{page.columns.map((column) =>
            <td key={column}>{row[column] === null ? <span className="null-value">-</span> : formatCell(row[column], dateColumns.includes(column))}</td>)}</tr>)}</tbody>
        </table>
      </div>}
      <div className="dataset-page-controls">
        <button className="button button-secondary" type="button" onClick={() => setPageNumber((value) => Math.max(1, value - 1))}
          disabled={isLoading || pageNumber <= 1}>Previous</button>
        <span role="status" aria-live="polite">{page ? `Rows ${firstRow.toLocaleString()}-${lastRow.toLocaleString()} of ${page.total_rows.toLocaleString()} · Page ${page.page} of ${page.total_pages}` : "Worksheet page"}</span>
        <button className="button button-secondary" type="button" onClick={() => setPageNumber((value) => value + 1)}
          disabled={isLoading || !page || pageNumber >= page.total_pages}>Next</button>
        {page && <form className="dataset-jump-form" onSubmit={goToPage}>
          <label htmlFor="dataset-page-number">Go to page</label>
          <input id="dataset-page-number" type="number" min={1} max={page.total_pages} value={pageInput}
            onChange={(event) => setPageInput(event.target.value)} />
          <button className="button button-quiet" type="submit" disabled={isLoading}>Go</button>
        </form>}
      </div>
    </>}
  </details>;
}

function formatCell(value: string | number | boolean, isDate: boolean): string {
  const text = String(value);
  if (!isDate) return text;
  const match = /^(\d{4})-(\d{2})(?:-(\d{2}))?/.exec(text);
  if (!match) return text;
  const year = Number(match[1]);
  const month = Number(match[2]);
  const day = match[3] ? Number(match[3]) : undefined;
  if (month < 1 || month > 12 || (day !== undefined && (day < 1 || day > 31))) return text;
  const displayDate = new Date(year, month - 1, day ?? 1);
  return new Intl.DateTimeFormat(undefined, {
    month: "long",
    year: day === undefined ? "numeric" : undefined,
    day: day === undefined ? undefined : "numeric",
  }).format(displayDate);
}
