import { useEffect, useRef } from "react";
import {
  FileText,
  LayoutGrid,
  List,
  MoreHorizontal,
  Plus,
  Presentation,
  Sparkles,
  Table2,
  Trash2,
  X,
} from "lucide-react";
import type { GenericPanelRow } from "../../types";
import { EDITOR_SERVICE_META, genericPanelString as field, type PanelModel } from "./useWorkspacePanels";
import { LinkOut, SearchBar } from "./PanelTools";

const filters = [
  ["anyone", "Recent"],
  ["me", "Owned by me"],
  ["others", "Shared with me"],
] as const;
function byline(item: GenericPanelRow) {
  const modified = field(item, "modified");
  return [
    field(item, "owner"),
    modified && new Date(modified).toLocaleDateString(undefined, { month: "short", day: "numeric" }),
  ]
    .filter(Boolean)
    .join(" · ");
}

export function EditorPanel({ model: m, onAsk }: { model: PanelModel; onAsk: (prompt: string) => void }) {
  const { activeEditorService, genericPanel: panel, editorsPreview: selected } = m;
  const service = activeEditorService;
  const previewRef = useRef<HTMLElement>(null);
  useEffect(() => {
    if (!selected) return;
    if (service === "sheets") previewRef.current?.scrollIntoView({ block: "nearest" });
    else previewRef.current?.closest(".pb-scroll")?.scrollTo(0, 0);
  }, [selected, service]);
  if (!service) return null;
  const { label, plural } = EDITOR_SERVICE_META[service];
  const Icon = service === "docs" ? FileText : service === "slides" ? Presentation : Table2;
  const grid = m.editorsViewMode === "grid";
  const file = selected && panel.activeItem?.id === selected.id ? panel.activeItem : selected;
  const preview = file && field(file, "preview_link");
  const card = file && (
    <article ref={previewRef} className={"pb-card pb-preview " + service}>
      <div className="pb-line">
        <span className="pb-icon">
          <Icon size={18} />
        </span>
        <div className="pb-grow">
          <strong>{field(file, "title")}</strong>
          <small>{byline(file)}</small>
        </div>
        <button aria-label="Close preview" onClick={() => m.setEditorsPreview(null)}>
          <X size={17} />
        </button>
      </div>
      {preview && /^https:\/\//i.test(preview) ? (
        <iframe title={field(file, "title") || "Preview"} src={preview} />
      ) : (
        <p>No preview available for this file.</p>
      )}
      <div className="pb-actions">
        <LinkOut label={"Open in " + label} href={field(file, "web_view_link")}>
          Open in {label}
        </LinkOut>
        <button
          className="pb-ask"
          onClick={() => {
            if (panel.activeItem?.id !== file.id) void m.openGenericPanelItem(file);
            onAsk(
              service === "sheets"
                ? "What stands out in this sheet?"
                : "Summarise this " + EDITOR_SERVICE_META[service].singular + ".",
            );
          }}
        >
          <Sparkles size={16} />
          {service === "sheets" ? "Ask about this sheet" : "Summarise in chat"}
        </button>
      </div>
    </article>
  );
  return (
    <div className="pb-scroll" onClick={() => m.setEditorsMenuFor(null)}>
      <SearchBar
        refresh={() => {
          m.setEditorsPreview(null);
          m.refreshGenericPanel();
        }}
        label={`Search ${EDITOR_SERVICE_META[activeEditorService].plural}`}
        value={m.editorsSearchDraft}
        change={m.setEditorsSearchDraft}
        submit={(q) => {
          m.setEditorsPreview(null);
          if (q) m.submitEditorsSearch();
          else m.clearEditorsSearch();
        }}
      >
        <button className="pb-new" disabled={!!m.editorsBusy} onClick={m.runEditorsCreateBlank}>
          <Plus size={16} />
          New
        </button>
      </SearchBar>
      <div className="pb-filters">
        <div className="pb-tabs" role="group" aria-label="Filter by owner">
          {filters.map(([key, text]) => (
            <button
              key={key}
              aria-pressed={key === m.editorsOwnerFilter}
              onClick={() => {
                m.setEditorsOwnerFilter(key);
                m.setEditorsPreview(null);
              }}
            >
              {text}
            </button>
          ))}
        </div>
        <button
          aria-label={grid ? "List view" : "Grid view"}
          title={grid ? "List view" : "Grid view"}
          onClick={() => m.setEditorsViewMode(grid ? "list" : "grid")}
        >
          {grid ? <List size={18} /> : <LayoutGrid size={18} />}
        </button>
      </div>
      {m.editorsBusy && <p role="status">{m.editorsBusy}</p>}
      {service !== "sheets" && card}
      {panel.loading ? (
        <p>Loading {plural}…</p>
      ) : !panel.rows.length ? (
        <p>No {plural} found</p>
      ) : (
        <>
          {file && service === "slides" && <p>Other presentations</p>}
          <div className={grid ? "pb-grid" : "pb-list"}>
            {panel.rows
              .filter((row) => service === "sheets" || row.id !== file?.id)
              .map((row) => {
                const title = field(row, "title") || "Untitled";
                const thumbnail = field(row, "thumbnail_link");
                const menu = m.editorsMenuFor === row.id;
                return (
                  <div className="pb-file" key={row.id} data-selected={file?.id === row.id}>
                    <button className="pb-main" onClick={() => m.openEditorsItem(row)}>
                      {grid ? (
                        <span className={"pb-thumb " + service}>
                          {thumbnail ? (
                            <img
                              alt=""
                              loading="lazy"
                              src={thumbnail}
                              onError={(e) => (e.currentTarget.hidden = true)}
                            />
                          ) : null}
                        </span>
                      ) : (
                        <span className="pb-icon">
                          <Icon size={18} />
                        </span>
                      )}
                      <span className="pb-grow">
                        <span className="pb-cut">{title}</span>
                        <small className="pb-cut">{byline(row)}</small>
                      </span>
                    </button>
                    <button
                      aria-label="More actions"
                      title={"More actions for " + title}
                      aria-expanded={menu}
                      onClick={(e) => {
                        e.stopPropagation();
                        m.setEditorsMenuFor(menu ? null : row.id);
                      }}
                    >
                      <MoreHorizontal size={17} />
                    </button>
                    {menu && (
                      <div className="pb-menu">
                        <button onClick={() => m.openEditorsItem(row)}>Preview</button>
                        <LinkOut label={"Open in " + label} href={field(row, "web_view_link")}>
                          Open in {label}
                        </LinkOut>
                        <button disabled={!!m.editorsBusy} onClick={() => m.runEditorsTrash(row)}>
                          <Trash2 size={16} />
                          Remove
                        </button>
                      </div>
                    )}
                  </div>
                );
              })}
          </div>
        </>
      )}
      {service === "sheets" && card}
    </div>
  );
}
