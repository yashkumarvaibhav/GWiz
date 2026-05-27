// HALLUCINATION_MITIGATION_PLAN.md §5 R2, §14 PR-2 #14.
//
// Deterministic frontend renderer for the `structured_blocks` channel on
// assistant message metadata. Every numeric cell shown on screen has
// already been validated against a real ToolExecution's result_json on
// the backend (R2 / PR-2 #12). The renderer's job is purely to display
// what the backend approved — no parsing, no inference, no Markdown.

import type { ReactNode } from "react";

import type { StructuredTable, StructuredTableCell } from "../types";

type Props = {
  blocks: StructuredTable[] | undefined | null;
};

function renderCellValue(cell: StructuredTableCell): ReactNode {
  if (cell === null || cell === undefined) {
    return "";
  }
  if (cell.value === null) {
    return "";
  }
  if (typeof cell.value === "boolean") {
    return cell.value ? "yes" : "no";
  }
  return String(cell.value);
}

function cellTitle(cell: StructuredTableCell | undefined): string | undefined {
  // The hover title surfaces provenance ahead of PR-3's full UI provenance
  // work (clickable source reveal). Cells with `source: null` are the
  // explicit "unknown" form and read as such.
  if (!cell) return undefined;
  if (cell.source === null) {
    return "value not present in any tool result this turn";
  }
  return `from tool_call ${cell.source.tool_call_id} at ${cell.source.json_path}`;
}

export function StructuredBlocksRenderer({ blocks }: Props) {
  if (!blocks || blocks.length === 0) {
    return null;
  }
  return (
    <div className="structured-blocks">
      {blocks.map((block, blockIndex) => (
        <section
          className="structured-block"
          key={`block-${blockIndex}-${block.title}`}
          aria-label={block.title}
        >
          <h4 className="structured-block-title">{block.title}</h4>
          <div className="structured-block-table-wrapper">
            <table className="structured-block-table">
              <thead>
                <tr>
                  {block.columns.map((column) => (
                    <th key={column.key} scope="col">
                      {column.label}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {block.rows.length === 0 ? (
                  <tr>
                    <td
                      className="structured-block-empty"
                      colSpan={block.columns.length || 1}
                    >
                      no rows
                    </td>
                  </tr>
                ) : (
                  block.rows.map((row, rowIndex) => (
                    <tr key={`row-${blockIndex}-${rowIndex}`}>
                      {block.columns.map((column) => {
                        const cell = row.cells?.[column.key];
                        return (
                          <td
                            key={column.key}
                            className={
                              cell?.value === "unknown" && cell?.source === null
                                ? "structured-block-cell structured-block-cell-unknown"
                                : "structured-block-cell"
                            }
                            data-source-tool-call-id={cell?.source?.tool_call_id ?? undefined}
                            data-source-json-path={cell?.source?.json_path ?? undefined}
                            title={cellTitle(cell)}
                          >
                            {renderCellValue(cell)}
                          </td>
                        );
                      })}
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </div>
          {block.notes ? <p className="structured-block-notes">{block.notes}</p> : null}
        </section>
      ))}
    </div>
  );
}
