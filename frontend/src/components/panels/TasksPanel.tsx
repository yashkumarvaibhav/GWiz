import { useState } from "react";
import {
  Check,
  Circle,
  ChevronDown,
  ChevronRight,
  Plus,
  Search,
  RotateCw,
  Trash2,
  CalendarDays,
} from "lucide-react";
import { genericPanelString as field, type PanelModel } from "./useWorkspacePanels";
import { LinkOut, SearchBar } from "./PanelTools";
import type { GenericPanelRow } from "../../types";

function TasksAddTaskComposer({
  busy,
  onCancel,
  onCreate,
}: {
  busy: boolean;
  onCancel: () => void;
  onCreate: (payload: { title: string; notes: string; due: string }) => void;
}) {
  const [title, setTitle] = useState("");
  const [notes, setNotes] = useState("");
  const [due, setDue] = useState("");

  const submit = () => {
    if (!title.trim() || busy) {
      return;
    }
    onCreate({ title: title.trim(), notes: notes.trim(), due });
  };

  return (
    <div className="pb-composer">
      <input
        autoFocus
        className="pb-composer-title"
        onChange={(event) => setTitle(event.target.value)}
        onKeyDown={(event) => {
          if (event.key === "Enter") {
            event.preventDefault();
            submit();
          } else if (event.key === "Escape") {
            onCancel();
          }
        }}
        placeholder="Title"
        value={title}
      />
      <textarea
        className="pb-composer-notes"
        onChange={(event) => setNotes(event.target.value)}
        placeholder="Details"
        rows={2}
        value={notes}
      />
      <div className="pb-composer-row">
        <input
          aria-label="Due date"
          className="pb-composer-date"
          onChange={(event) => setDue(event.target.value)}
          type="date"
          value={due}
        />
        <div className="pb-composer-actions">
          <button className="pb-composer-cancel" onClick={onCancel} type="button">
            Cancel
          </button>
          <button className="pb-composer-save" disabled={busy || !title.trim()} onClick={submit} type="button">
            {busy ? "Adding…" : "Add"}
          </button>
        </div>
      </div>
    </div>
  );
}

function TasksNewListForm({
  busy,
  onCancel,
  onCreate,
}: {
  busy: boolean;
  onCancel: () => void;
  onCreate: (title: string) => void;
}) {
  const [title, setTitle] = useState("");

  const submit = () => {
    if (!title.trim() || busy) {
      return;
    }
    onCreate(title.trim());
  };

  return (
    <div className="pb-newlist-form">
      <input
        autoFocus
        className="pb-newlist-input"
        onChange={(event) => setTitle(event.target.value)}
        onKeyDown={(event) => {
          if (event.key === "Enter") {
            event.preventDefault();
            submit();
          } else if (event.key === "Escape") {
            onCancel();
          }
        }}
        placeholder="Name of new list"
        value={title}
      />
      <button className="pb-composer-cancel" onClick={onCancel} type="button">
        Cancel
      </button>
      <button className="pb-composer-save" disabled={busy || !title.trim()} onClick={submit} type="button">
        {busy ? "Creating…" : "Create"}
      </button>
    </div>
  );
}

export function TasksPanel({ model: m }: { model: PanelModel }) {
  const [search, setSearch] = useState(false);
  const column = m.tasksBoard.find((c) => c.id === m.taskListId) ?? m.tasksBoard[0];
  const completed = column?.tasks.filter((t) => t.status === "completed") ?? [];
  const show = column && m.tasksShowCompleted[column.id];
  function task(item: GenericPanelRow) {
    const done = item.status === "completed";
    const due = field(item, "due");
    const date = due ? new Date(due.slice(0, 10) + "T00:00:00") : null;
    return (
      <div key={item.id} className="pb-task" data-selected={m.genericPanel.activeItem?.id === item.id}>
        <button aria-label={done ? "Mark incomplete" : "Mark complete"} onClick={() => m.runTaskToggle(item)}>
          {done ? <Check size={22} /> : <Circle size={23} />}
        </button>
        <button className="pb-grow" onClick={() => m.openGenericPanelItem(item)}>
          <span>{field(item, "title")}</span>
          <small>{field(item, "notes")}</small>
          {date && (
            <span
              className={"pb-chip " + (date < new Date(new Date().setHours(72, 0, 0, 0)) && !done ? "due" : "")}
            >
              <CalendarDays size={13} />
              {date.toLocaleDateString(undefined, { weekday: "short", month: "short", day: "numeric" })}
            </span>
          )}
        </button>
        <LinkOut label="Open in Google Tasks" href={field(item, "web_view_link")} />
        <button aria-label="Delete task" disabled={!!m.tasksBusy} onClick={() => m.runTaskDelete(item)}>
          <Trash2 size={16} />
        </button>
      </div>
    );
  }
  return (
    <div className="pb-scroll">
      <div className="pb-tools">
        <select
          className="pb-grow"
          aria-label="Task list"
          value={column?.id ?? ""}
          onChange={(e) => {
            m.setTaskListId(e.target.value);
            m.closeItem();
          }}
        >
          {m.tasksBoard.map((c) => (
            <option key={c.id} value={c.id}>
              {c.label}
            </option>
          ))}
        </select>
        <button title="New list" aria-label="New list" onClick={() => m.setTasksNewListOpen(true)}>
          <Plus size={18} />
        </button>
        <button title="Search" aria-label="Search tasks" onClick={() => setSearch(!search)}>
          <Search size={18} />
        </button>
        <button aria-label="Refresh" onClick={m.refreshTasksBoard}>
          <RotateCw size={17} />
        </button>
      </div>
      {search && (
        <SearchBar
          label="Search tasks"
          value={m.tasksSearchDraft}
          change={m.setTasksSearchDraft}
          submit={(query) => m.setGenericPanel((current) => ({ ...current, query }))}
        />
      )}
      {m.tasksNewListOpen && (
        <TasksNewListForm
          busy={!!m.tasksBusy}
          onCancel={() => m.setTasksNewListOpen(false)}
          onCreate={m.runTaskListCreate}
        />
      )}
      {column ? (
        <>
          {m.tasksComposerFor === column.id ? (
            <TasksAddTaskComposer
              busy={!!m.tasksBusy}
              onCancel={() => m.setTasksComposerFor(null)}
              onCreate={(data) => m.runTaskCreate(column.id, data)}
            />
          ) : (
            <button className="pb-add" onClick={() => m.setTasksComposerFor(column.id)}>
              <Plus size={18} />
              Add a task
            </button>
          )}
          <div className="pb-list">
            {!column.tasks.length && <p>No tasks yet</p>}
            {column.tasks.filter((t) => t.status !== "completed").map(task)}
            <button
              className="pb-completed"
              aria-expanded={!!show}
              onClick={() => m.setTasksShowCompleted((current) => ({ ...current, [column.id]: !show }))}
            >
              {show ? <ChevronDown size={16} /> : <ChevronRight size={16} />} Completed ({completed.length})
            </button>
            {show && completed.map(task)}
          </div>
        </>
      ) : (
        <p>{m.tasksBoardLoading ? "Loading tasks…" : "Create a list to start adding tasks."}</p>
      )}
    </div>
  );
}
