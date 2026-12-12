import { CSSProperties, useEffect, useRef, useState } from "react";
import {
  AlignLeft,
  CalendarDays,
  Sparkles,
  Pencil,
  ChevronLeft,
  ChevronRight,
  Clock,
  ExternalLink,
  MapPin,
  PanelLeft,
  Plus,
  RotateCw,
  Search,
  Trash2,
  Users,
  Video,
  X,
} from "lucide-react";

import {
  createCalendarEvent,
  deleteCalendarEvent,
  fetchCalendarEvent,
  fetchCalendarEvents,
  fetchCalendarList,
  respondCalendarEvent,
} from "../../api";
import { ChatNotice } from "../chat/ChatNotice";
import { type WorkspaceService } from "../shell/types";
import { selectWorkspaceAuthStatus, useAuthStore } from "../../stores/authStore";
import type { ConfirmationRecord, CalendarEventDetail, CalendarEventSummary, CalendarListEntry } from "../../types";

type CalendarViewMode = "day" | "week" | "month" | "schedule";
function isIsoDateOnly(value: string): boolean {
  return /^\d{4}-\d{2}-\d{2}$/.test(value);
}

function parseCalendarBoundary(value: string | null | undefined, isAllDay: boolean): Date | null {
  if (!value) {
    return null;
  }

  const parsed = new Date(isAllDay && isIsoDateOnly(value) ? `${value}T00:00:00` : value);
  return Number.isNaN(parsed.getTime()) ? null : parsed;
}

function startOfLocalDay(value: Date): Date {
  const nextValue = new Date(value);
  nextValue.setHours(0, 0, 0, 0);
  return nextValue;
}

function safeCalendarAnchor(anchorIso: string): Date {
  const anchor = new Date(anchorIso);
  return startOfLocalDay(Number.isNaN(anchor.getTime()) ? new Date() : anchor);
}

function shiftCalendarAnchorByView(anchorIso: string, view: CalendarViewMode, direction: 1 | -1): string {
  const nextValue = safeCalendarAnchor(anchorIso);
  if (view === "day") {
    nextValue.setDate(nextValue.getDate() + direction);
  } else if (view === "week") {
    nextValue.setDate(nextValue.getDate() + 7 * direction);
  } else {
    // Clamp to the 1st before changing months so e.g. Jan 31 can't skip February.
    nextValue.setDate(1);
    nextValue.setMonth(nextValue.getMonth() + direction);
  }
  return nextValue.toISOString();
}

function getCalendarRangeForView(anchorIso: string, view: CalendarViewMode): { start: string; end: string } {
  const start = safeCalendarAnchor(anchorIso);

  if (view === "day") {
    const end = new Date(start);
    end.setDate(end.getDate() + 1);
    return { start: start.toISOString(), end: end.toISOString() };
  }

  if (view === "week") {
    start.setDate(start.getDate() - ((start.getDay() + 6) % 7));
    const end = new Date(start);
    end.setDate(end.getDate() + 7);
    return { start: start.toISOString(), end: end.toISOString() };
  }

  if (view === "month") {
    start.setDate(1);
    start.setDate(start.getDate() - start.getDay());
    const end = new Date(start);
    end.setDate(end.getDate() + 42);
    return { start: start.toISOString(), end: end.toISOString() };
  }

  // schedule: the anchor's whole month
  start.setDate(1);
  const end = new Date(start);
  end.setMonth(end.getMonth() + 1);
  return { start: start.toISOString(), end: end.toISOString() };
}

function formatCalendarRangeLabel(anchorIso: string, view: CalendarViewMode, startIso: string, endIso: string): string {
  const anchor = safeCalendarAnchor(anchorIso);

  if (view === "day") {
    return anchor.toLocaleDateString([], { weekday: "long", month: "short", day: "numeric" });
  }
  if (view === "month" || view === "schedule") {
    return anchor.toLocaleDateString([], { month: "long", year: "numeric" });
  }

  const start = new Date(startIso);
  const inclusiveEnd = new Date(endIso);
  inclusiveEnd.setDate(inclusiveEnd.getDate() - 1);
  if (Number.isNaN(start.getTime()) || Number.isNaN(inclusiveEnd.getTime())) {
    return anchor.toLocaleDateString([], { month: "long", year: "numeric" });
  }
  const day = (date: Date) => date.toLocaleDateString([], { month: "short", day: "numeric" });
  return `${day(start)} – ${start.getMonth() === inclusiveEnd.getMonth() ? inclusiveEnd.getDate() : day(inclusiveEnd)}`;
}

function formatCalendarEventDate(
  start: string,
  end: string | null | undefined,
  isAllDay: boolean,
  mode: "list" | "detail" = "list",
): string {
  const startDate = parseCalendarBoundary(start, isAllDay);
  if (!startDate) {
    return "";
  }

  if (isAllDay) {
    const rawEndDate = parseCalendarBoundary(end, true);
    const endDate = rawEndDate ? new Date(rawEndDate) : null;
    if (endDate) {
      endDate.setDate(endDate.getDate() - 1);
    }

    const sameDay = !endDate || startDate.toDateString() === endDate.toDateString();
    if (sameDay) {
      return startDate.toLocaleDateString([], {
        weekday: mode === "detail" ? "long" : "short",
        month: "short",
        day: "numeric",
      });
    }

    return `${startDate.toLocaleDateString([], { month: "short", day: "numeric" })} - ${endDate?.toLocaleDateString([], { month: "short", day: "numeric" })}`;
  }

  const startLabel = startDate.toLocaleString(
    [],
    mode === "detail"
      ? {
          weekday: "long",
          month: "short",
          day: "numeric",
          hour: "numeric",
          minute: "2-digit",
        }
      : {
          weekday: "short",
          month: "short",
          day: "numeric",
          hour: "numeric",
          minute: "2-digit",
        },
  );
  const endDate = parseCalendarBoundary(end, false);
  if (!endDate) {
    return startLabel;
  }

  return `${startLabel} - ${endDate.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" })}`;
}

const hourHeight = (view: CalendarViewMode) => (view === "day" ? 72 : 64);

function pendingEvent(record?: ConfirmationRecord | null): CalendarEventSummary | null {
  const preview = record?.preview;
  if (
    record?.status !== "pending" ||
    !preview?.start ||
    !["calendar.event_invite", "calendar.event_create", "calendar.event_update"].includes(preview.kind)
  )
    return null;
  const allDay = isIsoDateOnly(preview.start);
  if (!parseCalendarBoundary(preview.start, allDay)) return null;
  return {
    id: "draft:" + record.id,
    status: "pending",
    title: preview.title || preview.subject || preview.summary,
    calendar_id: preview.calendar_id || "primary",
    start: preview.start,
    end: preview.end,
    is_all_day: allDay,
    attendee_count: preview.to?.length ?? 0,
  };
}

function eventTint(event: CalendarEventSummary, calendars: CalendarListEntry[]) {
  if (event.status === "pending") return "pending";
  const index = calendars.findIndex((c) => c.id === event.calendar_id);
  return ["info", "ok", "warn", "neutral"][Math.max(index, 0) % 4];
}

type CalendarCreatePrefill = {
  startIso: string;
  endIso: string;
  allDay: boolean;
};

const CALENDAR_VIEW_OPTIONS: Array<{ id: CalendarViewMode; label: string }> = [
  { id: "day", label: "Day" },
  { id: "week", label: "Week" },
  { id: "month", label: "Month" },
];

const CALENDAR_WEEKDAY_INITIALS = ["S", "M", "T", "W", "T", "F", "S"];

// Calendar identity colors are exempt from the app's graphic-identity
// palette (it is too small to tell calendars apart): we show each
// calendar in the color Google assigned it (calendarList backgroundColor),
// so the panel matches what the user already sees on calendar.google.com.
// This hash palette is only the fallback when the API returns no color —
// distinct hues, all readable with computed text color.
const CALENDAR_FALLBACK_COLORS = [
  "#7986cb",
  "#33b679",
  "#8e24aa",
  "#e67c73",
  "#039be5",
  "#f4511e",
  "#0b8043",
  "#3f51b5",
  "#616161",
];

export function calendarColor(calendarId: string, primary = false): string {
  if (primary || calendarId === "primary") {
    return "#ff7438";
  }
  let hash = 0;
  for (let index = 0; index < calendarId.length; index += 1) {
    hash = (hash * 31 + calendarId.charCodeAt(index)) | 0;
  }
  return CALENDAR_FALLBACK_COLORS[Math.abs(hash) % CALENDAR_FALLBACK_COLORS.length];
}

// Google calendar colors include bright fills and pastels where white text is
// unreadable; pick dark or light ink via WCAG luminance contrast.
export function calendarChipTextColor(background: string): string {
  const hex = background.replace("#", "").trim();
  const normalized = hex.length === 3 ? `${hex[0]}${hex[0]}${hex[1]}${hex[1]}${hex[2]}${hex[2]}` : hex;
  if (normalized.length !== 6) {
    return "#ffffff";
  }
  const red = parseInt(normalized.slice(0, 2), 16);
  const green = parseInt(normalized.slice(2, 4), 16);
  const blue = parseInt(normalized.slice(4, 6), 16);
  if (Number.isNaN(red) || Number.isNaN(green) || Number.isNaN(blue)) {
    return "#ffffff";
  }
  const toLinear = (channel: number) => {
    const srgb = channel / 255;
    return srgb <= 0.03928 ? srgb / 12.92 : ((srgb + 0.055) / 1.055) ** 2.4;
  };
  const bgLuminance = 0.2126 * toLinear(red) + 0.7152 * toLinear(green) + 0.0722 * toLinear(blue);
  // Compare WCAG contrast against #101012 (luminance ~0.00439) vs #ffffff.
  const whiteContrast = 1.05 / (bgLuminance + 0.05);
  const darkContrast = (bgLuminance + 0.05) / 0.054388;
  return darkContrast > whiteContrast ? "#101012" : "#ffffff";
}

export const CALENDAR_HIDDEN_STORAGE_KEY = "gwiz.calendar.hiddenCalendars";

function readHiddenCalendarIds(): string[] {
  try {
    const raw = localStorage.getItem(CALENDAR_HIDDEN_STORAGE_KEY);
    const parsed = raw ? JSON.parse(raw) : [];
    return Array.isArray(parsed) ? parsed.filter((value): value is string => typeof value === "string") : [];
  } catch {
    return [];
  }
}

function localDayKey(value: Date): string {
  return `${value.getFullYear()}-${String(value.getMonth() + 1).padStart(2, "0")}-${String(value.getDate()).padStart(2, "0")}`;
}

export function isSameLocalDay(a: Date, b: Date): boolean {
  return a.getFullYear() === b.getFullYear() && a.getMonth() === b.getMonth() && a.getDate() === b.getDate();
}

function calendarGmtLabel(): string {
  const offsetMinutes = -new Date().getTimezoneOffset();
  const sign = offsetMinutes >= 0 ? "+" : "-";
  const absolute = Math.abs(offsetMinutes);
  return `GMT${sign}${String(Math.floor(absolute / 60)).padStart(2, "0")}:${String(absolute % 60).padStart(2, "0")}`;
}

export function formatCalendarClockTime(value: Date): string {
  return value.toLocaleTimeString([], { hour: "numeric", minute: value.getMinutes() ? "2-digit" : undefined });
}

function formatCalendarHourLabel(hour: number): string {
  const date = new Date();
  date.setHours(hour, 0, 0, 0);
  return [9, 12].includes(hour)
    ? date.toLocaleTimeString([], { hour: "numeric" }).toLowerCase()
    : String(hour % 12 || 12);
}

function calendarRsvpLabel(status: string | null | undefined): string | null {
  switch (status) {
    case "accepted":
      return "Going";
    case "declined":
      return "Not going";
    case "tentative":
      return "Maybe";
    case "needsAction":
      return "Awaiting reply";
    default:
      return null;
  }
}

function formatCalendarEventTimeRange(event: CalendarEventSummary): string {
  if (event.is_all_day) {
    return "All day";
  }
  const start = parseCalendarBoundary(event.start, false);
  if (!start) {
    return "";
  }
  const end = parseCalendarBoundary(event.end, false);
  return end ? `${formatCalendarClockTime(start)} – ${formatCalendarClockTime(end)}` : formatCalendarClockTime(start);
}

// An event belongs in the all-day strip when it is all-day or spans more
// than one visible day (calendar.google.com puts multi-day timed events
// there too).
function isCalendarStripEvent(event: CalendarEventSummary): boolean {
  if (event.is_all_day) {
    return true;
  }
  const start = parseCalendarBoundary(event.start, false);
  const end = parseCalendarBoundary(event.end, false);
  if (!start || !end) {
    return false;
  }
  return !isSameLocalDay(start, new Date(end.getTime() - 1));
}

// Exclusive end day for strip math: all-day ends are exclusive dates, timed
// ends that land exactly on midnight should not bleed into the next day.
function calendarEventEndExclusive(event: CalendarEventSummary): Date | null {
  const end = parseCalendarBoundary(event.end, event.is_all_day);
  if (!end) {
    const start = parseCalendarBoundary(event.start, event.is_all_day);
    if (!start) {
      return null;
    }
    const fallback = startOfLocalDay(start);
    fallback.setDate(fallback.getDate() + 1);
    return fallback;
  }
  if (event.is_all_day) {
    return startOfLocalDay(end);
  }
  const dayStart = startOfLocalDay(end);
  if (end.getTime() === dayStart.getTime()) {
    return dayStart;
  }
  dayStart.setDate(dayStart.getDate() + 1);
  return dayStart;
}

type CalendarStripPlacement = {
  event: CalendarEventSummary;
  startColumn: number;
  span: number;
};

function buildCalendarStripPlacements(
  events: CalendarEventSummary[],
  rangeStart: Date,
  dayCount: number,
): CalendarStripPlacement[] {
  const rangeEnd = new Date(rangeStart);
  rangeEnd.setDate(rangeEnd.getDate() + dayCount);
  const placements: CalendarStripPlacement[] = [];
  for (const event of events) {
    const start = parseCalendarBoundary(event.start, event.is_all_day);
    const endExclusive = calendarEventEndExclusive(event);
    if (!start || !endExclusive || endExclusive <= rangeStart || start >= rangeEnd) {
      continue;
    }
    const startColumn = Math.max(0, Math.floor((startOfLocalDay(start).getTime() - rangeStart.getTime()) / 86400000));
    const endColumn = Math.min(dayCount, Math.ceil((endExclusive.getTime() - rangeStart.getTime()) / 86400000));
    placements.push({ event, startColumn, span: Math.max(1, endColumn - startColumn) });
  }
  placements.sort((a, b) => a.startColumn - b.startColumn || b.span - a.span);
  return placements;
}

type CalendarPositionedEvent = {
  event: CalendarEventSummary;
  top: number;
  height: number;
  leftPercent: number;
  widthPercent: number;
};

// Classic week-grid overlap layout: sort by start, group transitively
// overlapping events into clusters, then give each cluster member a column
// so simultaneous events share the day's width side by side.
function layoutCalendarDayEvents(
  events: CalendarEventSummary[],
  dayStart: Date,
  pixels: number,
): CalendarPositionedEvent[] {
  const dayEnd = new Date(dayStart);
  dayEnd.setDate(dayEnd.getDate() + 1);

  const items = events
    .map((event) => {
      const start = parseCalendarBoundary(event.start, false);
      if (!start) {
        return null;
      }
      const rawEnd = parseCalendarBoundary(event.end, false);
      const startMs = Math.max(start.getTime(), dayStart.getTime());
      const endMs = Math.min(rawEnd ? rawEnd.getTime() : startMs + 30 * 60000, dayEnd.getTime());
      const startMinutes = (startMs - dayStart.getTime()) / 60000;
      const endMinutes = Math.max(startMinutes + 15, (endMs - dayStart.getTime()) / 60000);
      return { event, startMinutes, endMinutes };
    })
    .filter((item): item is { event: CalendarEventSummary; startMinutes: number; endMinutes: number } => item !== null)
    .sort((a, b) => a.startMinutes - b.startMinutes || b.endMinutes - a.endMinutes);

  const positioned: CalendarPositionedEvent[] = [];
  let cluster: Array<{ item: (typeof items)[number]; column: number }> = [];
  let columnEnds: number[] = [];
  let clusterMaxEnd = -1;

  const flushCluster = () => {
    const columnCount = Math.max(1, columnEnds.length);
    for (const member of cluster) {
      const widthPercent = 100 / columnCount;
      positioned.push({
        event: member.item.event,
        top: (member.item.startMinutes / 60) * pixels,
        height: Math.max(18, ((member.item.endMinutes - member.item.startMinutes) / 60) * pixels - 2),
        leftPercent: member.column * widthPercent,
        widthPercent,
      });
    }
    cluster = [];
    columnEnds = [];
    clusterMaxEnd = -1;
  };

  for (const item of items) {
    if (cluster.length && item.startMinutes >= clusterMaxEnd) {
      flushCluster();
    }
    let column = columnEnds.findIndex((endMinutes) => endMinutes <= item.startMinutes);
    if (column === -1) {
      column = columnEnds.length;
      columnEnds.push(item.endMinutes);
    } else {
      columnEnds[column] = item.endMinutes;
    }
    cluster.push({ item, column });
    clusterMaxEnd = Math.max(clusterMaxEnd, item.endMinutes);
  }
  flushCluster();
  return positioned;
}

type CalendarScheduleGroup = {
  key: string;
  date: Date;
  events: CalendarEventSummary[];
};

function buildCalendarScheduleGroups(events: CalendarEventSummary[]): CalendarScheduleGroup[] {
  const groups = new Map<string, CalendarScheduleGroup>();
  for (const event of events) {
    const start = parseCalendarBoundary(event.start, event.is_all_day);
    if (!start) {
      continue;
    }
    const day = startOfLocalDay(start);
    const key = localDayKey(day);
    const existing = groups.get(key);
    if (existing) {
      existing.events.push(event);
    } else {
      groups.set(key, { key, date: day, events: [event] });
    }
  }
  return [...groups.values()].sort((a, b) => a.date.getTime() - b.date.getTime());
}

function sortCalendarEventsByStart(events: CalendarEventSummary[]): CalendarEventSummary[] {
  return [...events].sort((a, b) => {
    const aStart = parseCalendarBoundary(a.start, a.is_all_day)?.getTime() ?? 0;
    const bStart = parseCalendarBoundary(b.start, b.is_all_day)?.getTime() ?? 0;
    return aStart - bStart;
  });
}

// Prefilled "More options" hand-off to the real editor, via the public
// calendar.google.com event template.
function buildGoogleCalendarTemplateUrl(options: {
  title: string;
  description: string;
  location: string;
  start: Date;
  end: Date;
  allDay: boolean;
}): string {
  const pad = (value: number) => String(value).padStart(2, "0");
  const formatDate = (value: Date) => `${value.getFullYear()}${pad(value.getMonth() + 1)}${pad(value.getDate())}`;
  const formatDateTime = (value: Date) => `${formatDate(value)}T${pad(value.getHours())}${pad(value.getMinutes())}00`;
  const dates = options.allDay
    ? `${formatDate(options.start)}/${formatDate(options.end)}`
    : `${formatDateTime(options.start)}/${formatDateTime(options.end)}`;
  const params = new URLSearchParams({ action: "TEMPLATE", text: options.title, dates });
  if (options.description) {
    params.set("details", options.description);
  }
  if (options.location) {
    params.set("location", options.location);
  }
  return `https://calendar.google.com/calendar/render?${params.toString()}`;
}

// The rail's mini month: 6 fixed grid weeks, today filled, the main view's
// anchor day outlined, like the one under calendar.google.com's Create button.
function CalendarMiniMonth({
  monthDate,
  selectedKey,
  onShiftMonth,
  onPickDay,
}: {
  monthDate: Date;
  selectedKey: string;
  onShiftMonth: (direction: 1 | -1) => void;
  onPickDay: (day: Date) => void;
}) {
  const gridStart = new Date(monthDate.getFullYear(), monthDate.getMonth(), 1);
  gridStart.setDate(gridStart.getDate() - gridStart.getDay());
  const todayKey = localDayKey(new Date());
  const cells: Date[] = [];
  for (let index = 0; index < 42; index += 1) {
    const cell = new Date(gridStart);
    cell.setDate(cell.getDate() + index);
    cells.push(cell);
  }

  return (
    <div className="cal-mini">
      <div className="cal-mini-header">
        <span className="cal-mini-label">{monthDate.toLocaleDateString([], { month: "long", year: "numeric" })}</span>
        <span className="cal-mini-nav">
          <button aria-label="Previous month" className="cal-mini-arrow" onClick={() => onShiftMonth(-1)} type="button">
            <ChevronLeft aria-hidden="true" size={14} />
          </button>
          <button aria-label="Next month" className="cal-mini-arrow" onClick={() => onShiftMonth(1)} type="button">
            <ChevronRight aria-hidden="true" size={14} />
          </button>
        </span>
      </div>
      <div className="cal-mini-grid" role="grid">
        {CALENDAR_WEEKDAY_INITIALS.map((initial, index) => (
          <span className="cal-mini-weekday" key={`${initial}-${index}`}>
            {initial}
          </span>
        ))}
        {cells.map((cell) => {
          const key = localDayKey(cell);
          const classes = ["cal-mini-cell"];
          if (cell.getMonth() !== monthDate.getMonth()) {
            classes.push("outside");
          }
          if (key === todayKey) {
            classes.push("today");
          } else if (key === selectedKey) {
            classes.push("selected");
          }
          return (
            <button className={classes.join(" ")} key={key} onClick={() => onPickDay(cell)} type="button">
              {cell.getDate()}
            </button>
          );
        })}
      </div>
    </div>
  );
}

function toCalendarDateInput(value: Date): string {
  return localDayKey(value);
}

function toCalendarTimeInput(value: Date): string {
  return `${String(value.getHours()).padStart(2, "0")}:${String(value.getMinutes()).padStart(2, "0")}`;
}

// The quick-create card: title, date/time, guests, location, description,
// optional Meet link — modeled on calendar.google.com's create popup. Panel
// writes execute immediately (no chat confirmation gate), like Drive/Gmail.
function CalendarCreateDialog({
  calendars,
  defaultCalendarId,
  onClose,
  onSaved,
  prefill,
}: {
  calendars: CalendarListEntry[];
  defaultCalendarId: string;
  onClose: () => void;
  onSaved: (message: string) => void;
  prefill: CalendarCreatePrefill;
}) {
  const prefillStart = new Date(prefill.startIso);
  const prefillEnd = new Date(prefill.endIso);
  const inclusiveEnd = new Date(prefillEnd);
  if (prefill.allDay) {
    inclusiveEnd.setDate(inclusiveEnd.getDate() - 1);
  }

  const writableCalendars = calendars.filter(
    (entry) => entry.access_role === "owner" || entry.access_role === "writer",
  );

  const [title, setTitle] = useState("");
  const [allDay, setAllDay] = useState(prefill.allDay);
  const [startDate, setStartDate] = useState(toCalendarDateInput(prefillStart));
  const [startTime, setStartTime] = useState(toCalendarTimeInput(prefillStart));
  const [endDate, setEndDate] = useState(toCalendarDateInput(prefill.allDay ? inclusiveEnd : prefillEnd));
  const [endTime, setEndTime] = useState(toCalendarTimeInput(prefillEnd));
  const [guestsText, setGuestsText] = useState("");
  const [location, setLocation] = useState("");
  const [description, setDescription] = useState("");
  const [addMeet, setAddMeet] = useState(false);
  const [notifyGuests, setNotifyGuests] = useState(true);
  const [calendarId, setCalendarId] = useState(
    writableCalendars.some((entry) => entry.id === defaultCalendarId)
      ? defaultCalendarId
      : (writableCalendars[0]?.id ?? "primary"),
  );
  const [saving, setSaving] = useState(false);
  const [formError, setFormError] = useState<string | null>(null);

  useEffect(() => {
    const onKeyDown = (keyEvent: globalThis.KeyboardEvent) => {
      if (keyEvent.key === "Escape") {
        onClose();
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const guests = guestsText
    .split(/[\s,;]+/)
    .map((email) => email.trim())
    .filter(Boolean);

  const buildBoundaries = (): { start: string; end: string; startAt: Date; endAt: Date } | null => {
    if (allDay) {
      const startAt = new Date(`${startDate}T00:00:00`);
      const inclusive = new Date(`${endDate}T00:00:00`);
      if (Number.isNaN(startAt.getTime()) || Number.isNaN(inclusive.getTime())) {
        setFormError("Pick valid start and end dates.");
        return null;
      }
      const endExclusive = new Date(inclusive < startAt ? startAt : inclusive);
      endExclusive.setDate(endExclusive.getDate() + 1);
      return { start: startDate, end: toCalendarDateInput(endExclusive), startAt, endAt: endExclusive };
    }
    const startAt = new Date(`${startDate}T${startTime}:00`);
    const endAt = new Date(`${endDate}T${endTime}:00`);
    if (Number.isNaN(startAt.getTime()) || Number.isNaN(endAt.getTime())) {
      setFormError("Pick valid start and end times.");
      return null;
    }
    if (endAt <= startAt) {
      setFormError("The event has to end after it starts.");
      return null;
    }
    return {
      start: `${startDate}T${startTime}:00`,
      end: `${endDate}T${endTime}:00`,
      startAt,
      endAt,
    };
  };

  const submit = async () => {
    setFormError(null);
    const boundaries = buildBoundaries();
    if (!boundaries) {
      return;
    }
    setSaving(true);
    try {
      await createCalendarEvent({
        calendar_id: calendarId,
        title,
        description,
        location,
        start: boundaries.start,
        end: boundaries.end,
        is_all_day: allDay,
        time_zone: Intl.DateTimeFormat().resolvedOptions().timeZone,
        attendees: guests,
        add_meet: addMeet,
        notify_guests: notifyGuests,
      });
      onSaved("Event created");
    } catch {
      setFormError("Unable to create the event. Please try again.");
      setSaving(false);
    }
  };

  const moreOptionsUrl = (() => {
    const boundariesPreview = (() => {
      const startAt = allDay ? new Date(`${startDate}T00:00:00`) : new Date(`${startDate}T${startTime}:00`);
      const endAt = allDay ? new Date(`${endDate}T00:00:00`) : new Date(`${endDate}T${endTime}:00`);
      if (Number.isNaN(startAt.getTime()) || Number.isNaN(endAt.getTime())) {
        return null;
      }
      if (allDay) {
        endAt.setDate(endAt.getDate() + 1);
      }
      return { startAt, endAt };
    })();
    if (!boundariesPreview) {
      return "https://calendar.google.com/";
    }
    return buildGoogleCalendarTemplateUrl({
      title,
      description,
      location,
      start: boundariesPreview.startAt,
      end: boundariesPreview.endAt,
      allDay,
    });
  })();

  return (
    <div className="cal-dialog-backdrop" onClick={onClose}>
      <div
        aria-label="Create event"
        className="cal-dialog"
        onClick={(clickEvent) => clickEvent.stopPropagation()}
        role="dialog"
      >
        <div className="cal-dialog-bar">
          <span className="cal-dialog-bar-grip" />
          <button aria-label="Close" className="gm-icon-button" onClick={onClose} title="Close" type="button">
            <X aria-hidden="true" size={15} />
          </button>
        </div>
        <div className="cal-dialog-body">
          <input
            aria-label="Event title"
            autoFocus
            className="cal-dialog-title"
            onChange={(changeEvent) => setTitle(changeEvent.target.value)}
            placeholder="Add title"
            type="text"
            value={title}
          />

          <div className="cal-dialog-row">
            <Clock aria-hidden="true" className="cal-dialog-icon" size={16} />
            <div className="cal-dialog-when">
              <div className="cal-dialog-when-line">
                <input
                  aria-label="Start date"
                  className="cal-dialog-input"
                  onChange={(changeEvent) => {
                    setStartDate(changeEvent.target.value);
                    if (changeEvent.target.value > endDate) {
                      setEndDate(changeEvent.target.value);
                    }
                  }}
                  type="date"
                  value={startDate}
                />
                {!allDay ? (
                  <input
                    aria-label="Start time"
                    className="cal-dialog-input"
                    onChange={(changeEvent) => setStartTime(changeEvent.target.value)}
                    type="time"
                    value={startTime}
                  />
                ) : null}
                <span className="cal-dialog-when-dash">–</span>
                {!allDay ? (
                  <input
                    aria-label="End time"
                    className="cal-dialog-input"
                    onChange={(changeEvent) => setEndTime(changeEvent.target.value)}
                    type="time"
                    value={endTime}
                  />
                ) : null}
                <input
                  aria-label="End date"
                  className="cal-dialog-input"
                  onChange={(changeEvent) => setEndDate(changeEvent.target.value)}
                  type="date"
                  value={endDate}
                />
              </div>
              <label className="cal-dialog-allday">
                <input
                  checked={allDay}
                  onChange={(changeEvent) => setAllDay(changeEvent.target.checked)}
                  type="checkbox"
                />
                <span>All day</span>
              </label>
            </div>
          </div>

          <div className="cal-dialog-row">
            <Users aria-hidden="true" className="cal-dialog-icon" size={16} />
            <input
              aria-label="Guests"
              className="cal-dialog-field"
              onChange={(changeEvent) => setGuestsText(changeEvent.target.value)}
              placeholder="Add guests (email, comma separated)"
              type="text"
              value={guestsText}
            />
          </div>
          {guests.length ? (
            <div className="cal-dialog-row cal-dialog-subrow">
              <span className="cal-dialog-icon" />
              <label className="cal-dialog-allday">
                <input
                  checked={notifyGuests}
                  onChange={(changeEvent) => setNotifyGuests(changeEvent.target.checked)}
                  type="checkbox"
                />
                <span>Email invitations to guests</span>
              </label>
            </div>
          ) : null}

          <div className="cal-dialog-row">
            <Video aria-hidden="true" className="cal-dialog-icon" size={16} />
            <button
              className={`cal-dialog-meet ${addMeet ? "active" : ""}`}
              onClick={() => setAddMeet((value) => !value)}
              type="button"
            >
              {addMeet ? "Google Meet added" : "Add Google Meet video conferencing"}
            </button>
          </div>

          <div className="cal-dialog-row">
            <MapPin aria-hidden="true" className="cal-dialog-icon" size={16} />
            <input
              aria-label="Location"
              className="cal-dialog-field"
              onChange={(changeEvent) => setLocation(changeEvent.target.value)}
              placeholder="Add location"
              type="text"
              value={location}
            />
          </div>

          <div className="cal-dialog-row">
            <AlignLeft aria-hidden="true" className="cal-dialog-icon" size={16} />
            <textarea
              aria-label="Description"
              className="cal-dialog-field cal-dialog-description"
              onChange={(changeEvent) => setDescription(changeEvent.target.value)}
              placeholder="Add description"
              rows={2}
              value={description}
            />
          </div>

          {writableCalendars.length > 1 ? (
            <div className="cal-dialog-row">
              <CalendarDays aria-hidden="true" className="cal-dialog-icon" size={16} />
              <select
                aria-label="Calendar"
                className="cal-dialog-field"
                onChange={(changeEvent) => setCalendarId(changeEvent.target.value)}
                value={calendarId}
              >
                {writableCalendars.map((entry) => (
                  <option key={entry.id} value={entry.id}>
                    {entry.summary}
                  </option>
                ))}
              </select>
            </div>
          ) : null}

          {formError ? <ChatNotice notice={{ id: "calendar-save", variant: "error", detail: formError }} /> : null}
        </div>
        <div className="cal-dialog-footer">
          <a className="cal-dialog-more" href={moreOptionsUrl} rel="noreferrer noopener" target="_blank">
            More options
          </a>
          <button className="cal-dialog-save" disabled={saving} onClick={() => void submit()} type="button">
            {saving ? "Saving…" : "Save"}
          </button>
        </div>
      </div>
    </div>
  );
}

export function useCalendarPanel({
  activeService,
  formatWorkspaceError,
  compact,
  pending,
}: {
  activeService: WorkspaceService;
  formatWorkspaceError: (error: unknown, fallback: string) => string | null;
  compact: boolean;
  pending?: ConfirmationRecord | null;
}) {
  const status = useAuthStore(selectWorkspaceAuthStatus);
  const user = useAuthStore((state) => state.user);
  const [activeCalendarEvent, setActiveCalendarEvent] = useState<CalendarEventDetail | null>(null);
  const [calendarAnchorDate, setCalendarAnchorDate] = useState<string>(() => startOfLocalDay(new Date()).toISOString());
  const [calendarDetailLoading, setCalendarDetailLoading] = useState(false);
  const [calendarError, setCalendarError] = useState<string | null>(null);
  const [savedEvents, setCalendarEvents] = useState<CalendarEventSummary[]>([]);
  const [calendarLoading, setCalendarLoading] = useState(false);
  const [calendarView, setCalendarView] = useState<CalendarViewMode>(compact ? "day" : "week");
  const [calendars, setCalendars] = useState<CalendarListEntry[]>([]);
  const [visibleCalendarIds, setVisibleCalendarIds] = useState<string[]>([]);
  const [calendarRefreshNonce, setCalendarRefreshNonce] = useState(0);
  const [calendarSearchDraft, setCalendarSearchDraft] = useState("");
  const [calendarSearchQuery, setCalendarSearchQuery] = useState("");

  const [calendarMiniAnchor, setCalendarMiniAnchor] = useState<string>(() => startOfLocalDay(new Date()).toISOString());
  const [calendarPopoverPosition, setCalendarPopoverPosition] = useState<{ x: number; y: number } | null>(null);
  const [calendarDeleteArmed, setCalendarDeleteArmed] = useState(false);
  const [calendarActionBusy, setCalendarActionBusy] = useState(false);
  const [calendarBusyText, setCalendarBusyText] = useState<string | null>(null);
  const [calendarCreatePrefill, setCalendarCreatePrefill] = useState<CalendarCreatePrefill | null>(null);
  const [, setCalendarNowTick] = useState(0);
  const [calendarRailOpen, setCalendarRailOpen] = useState(false);
  const calendarGridScrollRef = useRef<HTMLDivElement | null>(null);
  const calendarRange = getCalendarRangeForView(calendarAnchorDate, calendarView);
  // Search sweeps a wide window (3 months back, 12 forward) instead of the
  // visible range, like calendar.google.com's search.
  const calendarSearchRange = (() => {
    const start = startOfLocalDay(new Date());
    start.setMonth(start.getMonth() - 3);
    const end = startOfLocalDay(new Date());
    end.setMonth(end.getMonth() + 12);
    return { start: start.toISOString(), end: end.toISOString() };
  })();
  const calendarFetchRange = calendarSearchQuery ? calendarSearchRange : calendarRange;

  useEffect(() => {
    let isDisposed = false;
    if (status !== "authenticated" || activeService !== "calendar" || calendars.length) {
      return () => {
        isDisposed = true;
      };
    }
    void (async () => {
      try {
        const payload = await fetchCalendarList();
        if (!isDisposed) {
          setCalendars(payload.calendars);
          // Honor calendars the user unchecked here before (stored locally;
          // we deliberately do not touch their calendar.google.com settings).
          const hiddenIds = readHiddenCalendarIds();
          setVisibleCalendarIds(
            payload.calendars
              .filter((entry) => entry.selected && !hiddenIds.includes(entry.id))
              .map((entry) => entry.id),
          );
        }
      } catch {
        // The rail just falls back to the primary calendar; the events
        // effect surfaces real access errors.
        if (!isDisposed) {
          setCalendars([]);
        }
      }
    })();
    return () => {
      isDisposed = true;
    };
  }, [activeService, calendars.length, status]);

  useEffect(() => {
    let isDisposed = false;

    if (status !== "authenticated" || activeService !== "calendar") {
      return () => {
        isDisposed = true;
      };
    }

    setCalendarLoading(true);

    const targetCalendarIds = calendars.length ? visibleCalendarIds : ["primary"];
    const query = calendarSearchQuery.trim() || undefined;

    void (async () => {
      try {
        const payloads = await Promise.all(
          targetCalendarIds.map((calendarId) =>
            fetchCalendarEvents(calendarFetchRange.start, calendarFetchRange.end, calendarId, query, 250),
          ),
        );
        if (!isDisposed) {
          setCalendarEvents(sortCalendarEventsByStart(payloads.flatMap((payload) => payload.events)));
          setCalendarError(null);
        }
      } catch (requestError) {
        if (!isDisposed) {
          setCalendarError(formatWorkspaceError(requestError, "Unable to load Calendar events."));
        }
      } finally {
        if (!isDisposed) {
          setCalendarLoading(false);
        }
      }
    })();

    return () => {
      isDisposed = true;
    };
  }, [
    activeService,
    calendarFetchRange.end,
    calendarFetchRange.start,
    calendarRefreshNonce,
    calendarSearchQuery,
    status,
    visibleCalendarIds,
    calendars.length,
    formatWorkspaceError,
  ]);

  // Keep the mini month in step when Today/chevrons/search move the main view.
  useEffect(() => {
    const anchor = safeCalendarAnchor(calendarAnchorDate);
    anchor.setDate(1);
    setCalendarMiniAnchor(anchor.toISOString());
  }, [calendarAnchorDate]);

  useEffect(() => {
    if (!calendarBusyText) {
      return;
    }
    const timer = setTimeout(() => setCalendarBusyText(null), 4000);
    return () => clearTimeout(timer);
  }, [calendarBusyText]);

  useEffect(() => {
    if (!calendarPopoverPosition) {
      return;
    }
    const onKeyDown = (keyEvent: globalThis.KeyboardEvent) => {
      if (keyEvent.key === "Escape") {
        setCalendarPopoverPosition(null);
        setCalendarDeleteArmed(false);
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [calendarPopoverPosition]);

  // Re-render the day/week grids every minute so the now line keeps moving.
  useEffect(() => {
    if (activeService !== "calendar" || (calendarView !== "day" && calendarView !== "week")) {
      return;
    }
    const timer = setInterval(() => setCalendarNowTick((tick) => tick + 1), 60000);
    return () => clearInterval(timer);
  }, [activeService, calendarView]);

  const draftEvent = pendingEvent(pending);
  const draftStart = draftEvent?.start;
  useEffect(() => {
    if (activeService !== "calendar" || !draftStart) return;
    const date = parseCalendarBoundary(draftStart, isIsoDateOnly(draftStart));
    if (date) setCalendarAnchorDate(startOfLocalDay(date).toISOString());
  }, [activeService, draftStart]);
  useEffect(() => {
    const node = calendarGridScrollRef.current;
    if (!node || calendarSearchQuery) return;
    const date = draftStart && !isIsoDateOnly(draftStart) ? new Date(draftStart) : null;
    const start =
      date && date >= new Date(calendarRange.start) && date < new Date(calendarRange.end)
        ? Math.max(
            0,
            Math.min(9, date.getHours() - 1),
            date.getHours() - Math.max(1, Math.floor(node.clientHeight / hourHeight(calendarView)) - 2),
          )
        : 9;
    node.scrollTop = start * hourHeight(calendarView) - 8;
    const draftBlock = node.querySelector<HTMLElement>('.cal-event-block[data-tint="pending"]');
    if (draftBlock && node.scrollWidth > node.clientWidth) {
      const bounds = draftBlock.getBoundingClientRect();
      node.scrollLeft += bounds.left - node.getBoundingClientRect().left - (node.clientWidth - bounds.width) / 2;
    }
  }, [activeService, calendarView, calendarRange.start, calendarRange.end, calendarSearchQuery, draftStart]);

  // Clicking an event opens a floating detail card next to the pointer,
  // clamped to the viewport, like the calendar.google.com event popover.
  const openCalendarEvent = async (eventId: string, calendarId: string, anchor: { x: number; y: number }) => {
    if (eventId.startsWith("draft:")) {
      setCalendarBusyText("Waiting for you · Review this event in chat.");
      return;
    }
    const popoverWidth = 380;
    const popoverHeight = 420;
    setCalendarPopoverPosition({
      x: Math.max(12, Math.min(anchor.x, window.innerWidth - popoverWidth - 12)),
      y: Math.max(12, Math.min(anchor.y, window.innerHeight - popoverHeight - 12)),
    });
    setCalendarDeleteArmed(false);
    setCalendarDetailLoading(true);
    setActiveCalendarEvent(null);
    try {
      const detail = await fetchCalendarEvent(eventId, calendarId);
      setActiveCalendarEvent(detail);
      setCalendarError(null);
    } catch (requestError) {
      setCalendarPopoverPosition(null);
      setCalendarError(formatWorkspaceError(requestError, "Unable to open the selected Calendar event."));
    } finally {
      setCalendarDetailLoading(false);
    }
  };

  const closeCalendarPopover = () => {
    setCalendarPopoverPosition(null);
    setCalendarDeleteArmed(false);
  };

  const goToCalendarToday = () => {
    setCalendarAnchorDate(startOfLocalDay(new Date()).toISOString());
  };

  const shiftCalendarView = (direction: 1 | -1) => {
    setCalendarAnchorDate((currentValue) => shiftCalendarAnchorByView(currentValue, calendarView, direction));
  };

  const changeCalendarView = (view: CalendarViewMode) => {
    clearCalendarSearch();
    setCalendarView(view);
  };

  const openCalendarDay = (day: Date) => {
    setCalendarAnchorDate(startOfLocalDay(day).toISOString());
    setCalendarView("day");
  };

  const submitCalendarSearch = () => {
    setCalendarSearchQuery(calendarSearchDraft.trim());
  };

  const clearCalendarSearch = () => {
    setCalendarSearchDraft("");
    setCalendarSearchQuery("");
  };

  const toggleCalendarVisibility = (calendarId: string) => {
    setVisibleCalendarIds((currentIds) => {
      const nextIds = currentIds.includes(calendarId)
        ? currentIds.filter((id) => id !== calendarId)
        : [...currentIds, calendarId];
      try {
        const hiddenIds = calendars.map((entry) => entry.id).filter((id) => !nextIds.includes(id));
        localStorage.setItem(CALENDAR_HIDDEN_STORAGE_KEY, JSON.stringify(hiddenIds));
      } catch {
        // Storage unavailable (private mode); the toggle still works for the session.
      }
      return nextIds;
    });
  };

  const runCalendarDelete = async () => {
    if (!activeCalendarEvent) {
      return;
    }
    setCalendarActionBusy(true);
    try {
      await deleteCalendarEvent(activeCalendarEvent.id, activeCalendarEvent.calendar_id);
      closeCalendarPopover();
      setActiveCalendarEvent(null);
      setCalendarBusyText("Event deleted");
      setCalendarRefreshNonce((nonce) => nonce + 1);
    } catch (requestError) {
      setCalendarError(formatWorkspaceError(requestError, "Unable to delete the event."));
    } finally {
      setCalendarActionBusy(false);
      setCalendarDeleteArmed(false);
    }
  };

  const runCalendarRsvp = async (response: "accepted" | "tentative" | "declined") => {
    if (!activeCalendarEvent) {
      return;
    }
    setCalendarActionBusy(true);
    try {
      const detail = await respondCalendarEvent(activeCalendarEvent.id, activeCalendarEvent.calendar_id, response);
      setActiveCalendarEvent(detail);
      setCalendarBusyText("RSVP saved");
    } catch (requestError) {
      setCalendarError(formatWorkspaceError(requestError, "Unable to update your RSVP."));
    } finally {
      setCalendarActionBusy(false);
    }
  };

  // Empty-slot clicks prefill the create dialog with the clicked time, like
  // clicking the grid in calendar.google.com.
  const openCalendarCreate = (prefillStart?: Date, allDay = false) => {
    const base =
      prefillStart ??
      (() => {
        const next = new Date();
        const anchor = safeCalendarAnchor(calendarAnchorDate);
        next.setFullYear(anchor.getFullYear(), anchor.getMonth(), anchor.getDate());
        next.setMinutes(next.getMinutes() < 30 ? 30 : 60, 0, 0);
        return next;
      })();
    const end = new Date(base);
    if (allDay) {
      end.setDate(end.getDate() + 1);
    } else {
      end.setHours(end.getHours() + 1);
    }
    setCalendarCreatePrefill({ startIso: base.toISOString(), endIso: end.toISOString(), allDay });
  };

  const handleCalendarSlotClick = (day: Date, clientYOffset: number) => {
    const minutes = Math.max(
      0,
      Math.min(23.5 * 60, Math.floor(((clientYOffset / hourHeight(calendarView)) * 60) / 30) * 30),
    );
    const slotStart = new Date(day);
    slotStart.setMinutes(minutes, 0, 0);
    openCalendarCreate(slotStart, false);
  };

  const calendarEvents =
    draftEvent && !calendarSearchQuery
      ? [...savedEvents.filter((event) => event.id !== pending?.preview.event_id), draftEvent]
      : savedEvents;
  const [weekends, setWeekends] = useState(false);
  const showWeekend =
    weekends ||
    calendarEvents.some((event) => {
      const start = parseCalendarBoundary(event.start, event.is_all_day);
      return start && [0, 6].includes(start.getDay());
    });
  const weekEnd = new Date(calendarRange.end);
  if (!showWeekend) weekEnd.setDate(weekEnd.getDate() - 2);
  const calendarRangeLabel = formatCalendarRangeLabel(
    calendarAnchorDate,
    calendarView,
    calendarRange.start,
    weekEnd.toISOString(),
  );
  const calendarScheduleGroups = buildCalendarScheduleGroups(calendarEvents);
  const calendarNow = new Date();
  const calendarRailVisible = calendarRailOpen;
  const calendarPrimaryId = calendars.find((entry) => entry.primary)?.id ?? "primary";
  // Each calendar shows in its real Google-assigned color so the panel
  // matches calendar.google.com; the hash palette only covers gaps.
  const calendarDisplayColor = (calendarId: string) =>
    calendars.find((entry) => entry.id === calendarId)?.background_color ??
    calendarColor(calendarId, calendarId === calendarPrimaryId);
  const calendarEventColor = (event: CalendarEventSummary) => calendarDisplayColor(event.calendar_id);

  const calendarGridDays: Date[] = (() => {
    if (activeService !== "calendar" || (calendarView !== "day" && calendarView !== "week") || calendarSearchQuery) {
      return [];
    }
    const start = new Date(calendarRange.start);
    const count = calendarView === "day" ? 1 : showWeekend ? 7 : 5;
    return Array.from({ length: count }, (_, index) => {
      const day = new Date(start);
      day.setDate(day.getDate() + index);
      return day;
    });
  })();
  const calendarGridTemplateStyle: CSSProperties = {
    gridTemplateColumns: `${calendarView === "day" ? 56 : 44}px repeat(${Math.max(calendarGridDays.length, 1)}, minmax(0, 1fr))`,
  };
  const calendarStripPlacements = calendarGridDays.length
    ? buildCalendarStripPlacements(
        calendarEvents.filter(isCalendarStripEvent),
        calendarGridDays[0],
        calendarGridDays.length,
      )
    : [];
  const calendarTimedEventsByDay = (() => {
    const map = new Map<string, CalendarEventSummary[]>();
    if (!calendarGridDays.length) {
      return map;
    }
    for (const event of calendarEvents) {
      if (isCalendarStripEvent(event)) {
        continue;
      }
      const start = parseCalendarBoundary(event.start, false);
      if (!start) {
        continue;
      }
      const key = localDayKey(start);
      const bucket = map.get(key);
      if (bucket) {
        bucket.push(event);
      } else {
        map.set(key, [event]);
      }
    }
    return map;
  })();
  const calendarMonthCells = (() => {
    if (activeService !== "calendar" || calendarView !== "month" || calendarSearchQuery) {
      return [] as Array<{ date: Date; events: CalendarEventSummary[] }>;
    }
    const gridStart = new Date(calendarRange.start);
    const cells = Array.from({ length: 42 }, (_, index) => {
      const date = new Date(gridStart);
      date.setDate(date.getDate() + index);
      return { date, events: [] as CalendarEventSummary[] };
    });
    const indexByKey = new Map(cells.map((cell, index) => [localDayKey(cell.date), index] as const));
    const gridEnd = new Date(cells[cells.length - 1].date);
    gridEnd.setDate(gridEnd.getDate() + 1);
    for (const event of calendarEvents) {
      const eventStart = parseCalendarBoundary(event.start, event.is_all_day);
      const endExclusive = calendarEventEndExclusive(event);
      if (!eventStart || !endExclusive) {
        continue;
      }
      const cursor = startOfLocalDay(eventStart);
      while (cursor < endExclusive && cursor < gridEnd) {
        const cellIndex = indexByKey.get(localDayKey(cursor));
        if (cellIndex !== undefined) {
          cells[cellIndex].events.push(event);
        }
        cursor.setDate(cursor.getDate() + 1);
      }
    }
    for (const cell of cells) {
      cell.events.sort((a, b) => {
        const stripDelta = Number(isCalendarStripEvent(b)) - Number(isCalendarStripEvent(a));
        if (stripDelta) {
          return stripDelta;
        }
        const aStart = parseCalendarBoundary(a.start, a.is_all_day)?.getTime() ?? 0;
        const bStart = parseCalendarBoundary(b.start, b.is_all_day)?.getTime() ?? 0;
        return aStart - bStart;
      });
    }
    return cells;
  })();

  const renderCalendarSchedule = (groups: CalendarScheduleGroup[], emptyTitle: string, emptyCopy: string) =>
    groups.length ? (
      <div key="schedule" className="cal-schedule">
        {groups.map((group) => {
          const isToday = isSameLocalDay(group.date, calendarNow);
          return (
            <div className="cal-schedule-row" key={group.key}>
              <button className="cal-schedule-date" onClick={() => openCalendarDay(group.date)} type="button">
                <span className={`cal-schedule-daynum ${isToday ? "today" : ""}`}>{group.date.getDate()}</span>
                <span className="cal-schedule-dayname">
                  {group.date.toLocaleDateString([], { month: "short", weekday: "short" })}
                </span>
              </button>
              <div className="cal-schedule-events">
                {sortCalendarEventsByStart(group.events).map((event) => (
                  <button
                    data-tint={eventTint(event, calendars)}
                    className="cal-schedule-event"
                    key={`${event.calendar_id}-${event.id}`}
                    onClick={(clickEvent) =>
                      void openCalendarEvent(event.id, event.calendar_id, {
                        x: clickEvent.clientX,
                        y: clickEvent.clientY,
                      })
                    }
                    type="button"
                  >
                    <span className="cal-event-dot" style={{ background: calendarEventColor(event) }} />
                    <span className="cal-schedule-time">{formatCalendarEventTimeRange(event)}</span>
                    <span className="cal-schedule-title">
                      {event.title}
                      {event.status === "pending" && " · Waiting for you"}
                    </span>
                    {event.location ? <span className="cal-schedule-location">{event.location}</span> : null}
                  </button>
                ))}
              </div>
            </div>
          );
        })}
      </div>
    ) : (
      <div className="cal-empty">
        <h3>{emptyTitle}</h3>
        <p>{emptyCopy}</p>
      </div>
    );
  useEffect(() => {
    if (status !== "authenticated") {
      setCalendarAnchorDate(startOfLocalDay(new Date()).toISOString());
      setCalendarDetailLoading(false);
      setCalendarError(null);
      setCalendarEvents([]);
      setCalendarLoading(false);
      setCalendarView(compact ? "day" : "week");
      setCalendars([]);
      setVisibleCalendarIds([]);
      setCalendarSearchDraft("");
      setCalendarSearchQuery("");
      setCalendarPopoverPosition(null);
      setCalendarCreatePrefill(null);

      setActiveCalendarEvent(null);
    }
  }, [status, compact]);
  return {
    user,
    activeCalendarEvent,
    calendarAnchorDate,
    calendarDetailLoading,
    calendarError,
    setCalendarError,
    calendarLoading,
    calendarView,
    calendars,
    visibleCalendarIds,
    setCalendarRefreshNonce,
    calendarSearchDraft,
    setCalendarSearchDraft,
    calendarSearchQuery,
    weekends,
    setWeekends,
    calendarMiniAnchor,
    setCalendarMiniAnchor,
    calendarPopoverPosition,
    calendarDeleteArmed,
    setCalendarDeleteArmed,
    calendarActionBusy,
    calendarBusyText,
    setCalendarBusyText,
    calendarCreatePrefill,
    setCalendarCreatePrefill,
    setCalendarRailOpen,
    calendarGridScrollRef,
    openCalendarEvent,
    closeCalendarPopover,
    goToCalendarToday,
    shiftCalendarView,
    changeCalendarView,
    openCalendarDay,
    submitCalendarSearch,
    clearCalendarSearch,
    toggleCalendarVisibility,
    runCalendarDelete,
    runCalendarRsvp,
    openCalendarCreate,
    handleCalendarSlotClick,
    calendarRangeLabel,
    calendarScheduleGroups,
    calendarNow,
    calendarRailVisible,
    calendarPrimaryId,
    calendarDisplayColor,
    calendarEventColor,
    calendarGridDays,
    calendarGridTemplateStyle,
    calendarStripPlacements,
    calendarTimedEventsByDay,
    calendarMonthCells,
    renderCalendarSchedule,
  };
}

export function CalendarPanel({
  model,
  canEditCalendar,
  onAsk,
}: {
  onAsk: (date: Date) => void;
  canEditCalendar: boolean;
  model: ReturnType<typeof useCalendarPanel>;
}) {
  const {
    user,
    activeCalendarEvent,
    calendarAnchorDate,
    calendarDetailLoading,
    calendarError,
    setCalendarError,
    calendarLoading,
    calendarView,
    calendars,
    visibleCalendarIds,
    setCalendarRefreshNonce,
    calendarSearchDraft,
    setCalendarSearchDraft,
    calendarSearchQuery,
    weekends,
    setWeekends,
    calendarMiniAnchor,
    setCalendarMiniAnchor,
    calendarPopoverPosition,
    calendarDeleteArmed,
    setCalendarDeleteArmed,
    calendarActionBusy,
    calendarBusyText,
    setCalendarBusyText,
    calendarCreatePrefill,
    setCalendarCreatePrefill,
    setCalendarRailOpen,
    calendarGridScrollRef,
    openCalendarEvent,
    closeCalendarPopover,
    goToCalendarToday,
    shiftCalendarView,
    changeCalendarView,
    openCalendarDay,
    submitCalendarSearch,
    clearCalendarSearch,
    toggleCalendarVisibility,
    runCalendarDelete,
    runCalendarRsvp,
    openCalendarCreate,
    handleCalendarSlotClick,
    calendarRangeLabel,
    calendarScheduleGroups,
    calendarNow,
    calendarRailVisible,
    calendarPrimaryId,
    calendarDisplayColor,
    calendarEventColor,
    calendarGridDays,
    calendarGridTemplateStyle,
    calendarStripPlacements,
    calendarTimedEventsByDay,
    calendarMonthCells,
    renderCalendarSchedule,
  } = model;
  return (
    <section
      className="service-subpanel panel-a cal-shell"
      data-view={calendarView}
      style={{ "--hour": hourHeight(calendarView) + "px" } as CSSProperties}
    >
      {calendarError && (
        <ChatNotice
          notice={{ id: "calendar", variant: "error", detail: calendarError, onDismiss: () => setCalendarError(null) }}
        />
      )}
      <div className="cal-topbar">
        <button className="cal-today-button" onClick={goToCalendarToday} title="Jump to today" type="button">
          Today
        </button>
        <button
          aria-label="Previous"
          className="gm-icon-button"
          onClick={() => shiftCalendarView(-1)}
          title="Previous"
          type="button"
        >
          <ChevronLeft aria-hidden="true" size={18} />
        </button>
        <button
          aria-label="Next"
          className="gm-icon-button"
          onClick={() => shiftCalendarView(1)}
          title="Next"
          type="button"
        >
          <ChevronRight aria-hidden="true" size={18} />
        </button>
        <h3 className="cal-range-label">{calendarRangeLabel}</h3>
        <div className="pa-segments" role="group" aria-label="Calendar view">
          {CALENDAR_VIEW_OPTIONS.map((option) => (
            <button
              key={option.id}
              type="button"
              aria-pressed={calendarView === option.id}
              onClick={() => changeCalendarView(option.id)}
            >
              {option.label}
            </button>
          ))}
        </div>
      </div>
      {calendarLoading ? <div className="cal-loading-bar" /> : null}
      {calendarBusyText ? <div className="cal-busy">{calendarBusyText}</div> : null}

      <div className="cal-body">
        {calendarRailVisible ? (
          <aside className="cal-rail overlay">
            <label className="cal-rail-calendar">
              <input type="checkbox" checked={weekends} onChange={(event) => setWeekends(event.target.checked)} />
              Always show weekends
            </label>
            <CalendarMiniMonth
              monthDate={safeCalendarAnchor(calendarMiniAnchor)}
              onPickDay={(day) => {
                openCalendarDay(day);
                setCalendarRailOpen(false);
              }}
              onShiftMonth={(direction) =>
                setCalendarMiniAnchor((currentValue) => {
                  const next = safeCalendarAnchor(currentValue);
                  next.setDate(1);
                  next.setMonth(next.getMonth() + direction);
                  return next.toISOString();
                })
              }
              selectedKey={localDayKey(safeCalendarAnchor(calendarAnchorDate))}
            />
            {calendars.length ? (
              <div className="cal-rail-section">
                <p className="cal-rail-heading">My calendars</p>
                {calendars.map((entry) => (
                  <label className="cal-rail-calendar" key={entry.id}>
                    <input
                      checked={visibleCalendarIds.includes(entry.id)}
                      onChange={() => toggleCalendarVisibility(entry.id)}
                      type="checkbox"
                    />
                    <span className="cal-cal-dot" style={{ background: calendarDisplayColor(entry.id) }} />
                    <span className="cal-cal-name">
                      {entry.primary ? user?.name?.trim() || entry.summary : entry.summary}
                    </span>
                  </label>
                ))}
              </div>
            ) : null}
          </aside>
        ) : null}

        <div className="cal-main">
          {calendarSearchQuery ? (
            renderCalendarSchedule(
              calendarScheduleGroups,
              `No results for “${calendarSearchQuery}”`,
              "Try another search, or clear it to go back to the calendar.",
            )
          ) : calendarView === "schedule" ? (
            renderCalendarSchedule(
              calendarScheduleGroups,
              "Nothing planned this month",
              "Events you create or get invited to will show up here.",
            )
          ) : calendarView === "month" ? (
            <div key="month" className="cal-month">
              <div className="cal-month-weekdays">
                {["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"].map((weekday) => (
                  <span key={weekday}>{weekday}</span>
                ))}
              </div>
              <div className="cal-month-grid">
                {calendarMonthCells.map((cell) => {
                  const isToday = isSameLocalDay(cell.date, calendarNow);
                  const outsideMonth = cell.date.getMonth() !== safeCalendarAnchor(calendarAnchorDate).getMonth();
                  const chips = cell.events.slice(0, 3);
                  const overflowCount = cell.events.length - chips.length;
                  return (
                    <div
                      className={`cal-month-cell ${outsideMonth ? "outside" : ""}`}
                      key={localDayKey(cell.date)}
                      onClick={(clickEvent) => {
                        if (canEditCalendar && clickEvent.target === clickEvent.currentTarget) {
                          openCalendarCreate(cell.date, true);
                        }
                      }}
                    >
                      <button
                        className={`cal-month-daynum ${isToday ? "today" : ""}`}
                        onClick={() => openCalendarDay(cell.date)}
                        type="button"
                      >
                        {cell.date.getDate() === 1
                          ? cell.date.toLocaleDateString([], { day: "numeric", month: "short" })
                          : cell.date.getDate()}
                      </button>
                      {chips.map((event) =>
                        isCalendarStripEvent(event) ? (
                          <button
                            data-tint={eventTint(event, calendars)}
                            className="cal-month-chip allday"
                            key={`${event.calendar_id}-${event.id}`}
                            onClick={(clickEvent) =>
                              void openCalendarEvent(event.id, event.calendar_id, {
                                x: clickEvent.clientX,
                                y: clickEvent.clientY,
                              })
                            }
                            type="button"
                          >
                            {event.title}
                            {event.status === "pending" && " · Waiting for you"}
                          </button>
                        ) : (
                          <button
                            data-tint={eventTint(event, calendars)}
                            className="cal-month-chip"
                            key={`${event.calendar_id}-${event.id}`}
                            onClick={(clickEvent) =>
                              void openCalendarEvent(event.id, event.calendar_id, {
                                x: clickEvent.clientX,
                                y: clickEvent.clientY,
                              })
                            }
                            type="button"
                          >
                            <span className="cal-event-dot" style={{ background: calendarEventColor(event) }} />
                            <span className="cal-month-chip-time">
                              {(() => {
                                const start = parseCalendarBoundary(event.start, false);
                                return start ? formatCalendarClockTime(start) : "";
                              })()}
                            </span>
                            <span className="cal-month-chip-title">
                              {event.title}
                              {event.status === "pending" && " · Waiting for you"}
                            </span>
                          </button>
                        ),
                      )}
                      {overflowCount > 0 ? (
                        <button className="cal-month-more" onClick={() => openCalendarDay(cell.date)} type="button">
                          +{overflowCount} more
                        </button>
                      ) : null}
                    </div>
                  );
                })}
              </div>
            </div>
          ) : (
            <div className="cal-grid-scroll" ref={calendarGridScrollRef}>
              <div className="cal-grid-sticky">
                <div className="cal-grid-head" style={calendarGridTemplateStyle}>
                  <div className="cal-grid-corner" aria-label={calendarGmtLabel()} title={calendarGmtLabel()}></div>
                  {calendarGridDays.map((day) => {
                    const isToday = isSameLocalDay(day, calendarNow);
                    return (
                      <button
                        className={`cal-day-head ${isToday ? "today" : ""}`}
                        key={localDayKey(day)}
                        onClick={() => openCalendarDay(day)}
                        type="button"
                      >
                        <span className="cal-day-head-name">{day.toLocaleDateString([], { weekday: "short" })}</span>
                        <span className="cal-day-head-num">{day.getDate()}</span>
                      </button>
                    );
                  })}
                </div>
                {calendarStripPlacements.length ? (
                  <div className="cal-allday" style={calendarGridTemplateStyle}>
                    <div className="cal-grid-corner" />
                    <div
                      className="cal-allday-lanes"
                      style={{
                        gridColumn: `2 / span ${Math.max(calendarGridDays.length, 1)}`,
                        gridTemplateColumns: `repeat(${Math.max(calendarGridDays.length, 1)}, minmax(0, 1fr))`,
                      }}
                    >
                      {calendarStripPlacements.map((placement) => (
                        <button
                          data-tint={eventTint(placement.event, calendars)}
                          className="cal-strip-chip"
                          key={`${placement.event.calendar_id}-${placement.event.id}-${placement.startColumn}`}
                          onClick={(clickEvent) =>
                            void openCalendarEvent(placement.event.id, placement.event.calendar_id, {
                              x: clickEvent.clientX,
                              y: clickEvent.clientY,
                            })
                          }
                          style={{
                            gridColumn: `${placement.startColumn + 1} / span ${placement.span}`,
                          }}
                          type="button"
                        >
                          {placement.event.title}
                          {placement.event.status === "pending" && " · Waiting for you"}
                        </button>
                      ))}
                    </div>
                  </div>
                ) : null}
              </div>
              <div className="cal-grid-canvas" style={calendarGridTemplateStyle}>
                <div className="cal-gutter">
                  {Array.from({ length: 24 }, (_, hour) => (
                    <div className="cal-gutter-cell" key={hour}>
                      {hour ? <span className="cal-gutter-label">{formatCalendarHourLabel(hour)}</span> : null}
                    </div>
                  ))}
                </div>
                {calendarGridDays.map((day) => {
                  const positioned = layoutCalendarDayEvents(
                    calendarTimedEventsByDay.get(localDayKey(day)) ?? [],
                    day,
                    hourHeight(calendarView),
                  );
                  const isToday = isSameLocalDay(day, calendarNow);
                  return (
                    <div
                      className="cal-day-col"
                      data-today={isToday}
                      key={localDayKey(day)}
                      onClick={(clickEvent) => {
                        if (!canEditCalendar || clickEvent.target !== clickEvent.currentTarget) {
                          return;
                        }
                        const bounds = clickEvent.currentTarget.getBoundingClientRect();
                        handleCalendarSlotClick(day, clickEvent.clientY - bounds.top);
                      }}
                    >
                      {positioned.map((placement) => (
                        <button
                          data-tint={eventTint(placement.event, calendars)}
                          title={placement.event.title + " · " + formatCalendarEventTimeRange(placement.event)}
                          className={`cal-event-block ${placement.height < 54 ? "compact" : ""} ${placement.height < 40 ? "short" : ""} ${
                            activeCalendarEvent?.id === placement.event.id ? "active" : ""
                          }`}
                          key={`${placement.event.calendar_id}-${placement.event.id}-${placement.leftPercent}`}
                          onClick={(clickEvent) => {
                            clickEvent.stopPropagation();
                            void openCalendarEvent(placement.event.id, placement.event.calendar_id, {
                              x: clickEvent.clientX,
                              y: clickEvent.clientY,
                            });
                          }}
                          style={{
                            height:
                              placement.event.status === "pending"
                                ? Math.max(58, placement.height - 2)
                                : placement.height - 2,
                            left: `${placement.leftPercent}%`,
                            top: placement.top + 2,
                            width: `calc(${placement.widthPercent}% - 6px)`,
                          }}
                          type="button"
                        >
                          <span className="cal-event-block-title">{placement.event.title}</span>
                          <span className="cal-event-block-time">
                            {placement.event.status === "pending"
                              ? "Waiting for you"
                              : formatCalendarEventTimeRange(placement.event)
                                  .toLowerCase()
                                  .replace(calendarView === "week" ? /\s?[ap]m/g : / [ap]m(?= –)/, "")}
                            {calendarView === "day" && placement.event.location ? " · " + placement.event.location : ""}
                          </span>
                        </button>
                      ))}
                      {isToday ? (
                        <div
                          className="cal-now-line"
                          style={{
                            top:
                              ((calendarNow.getHours() * 60 + calendarNow.getMinutes()) / 60) *
                              hourHeight(calendarView),
                          }}
                        >
                          <span className="cal-now-dot" />
                        </div>
                      ) : null}
                    </div>
                  );
                })}
              </div>
            </div>
          )}
        </div>
      </div>

      <div className="cal-tools">
        <button
          aria-label={calendarRailVisible ? "Hide calendar list" : "Show calendar list"}
          className="gm-icon-button"
          onClick={() => setCalendarRailOpen(!calendarRailVisible)}
          title={calendarRailVisible ? "Hide calendar list" : "Show calendar list"}
          type="button"
        >
          <PanelLeft aria-hidden="true" size={16} />
        </button>

        <form
          className="gm-search cal-search"
          onSubmit={(event) => {
            event.preventDefault();
            submitCalendarSearch();
          }}
          role="search"
        >
          <Search aria-hidden="true" className="gm-search-icon" size={16} />
          <input
            aria-label="Search events"
            className="gm-search-input"
            onChange={(event) => setCalendarSearchDraft(event.target.value)}
            placeholder="Search events"
            type="text"
            value={calendarSearchDraft}
          />
          {calendarSearchDraft || calendarSearchQuery ? (
            <button
              aria-label="Clear search"
              className="gm-search-clear"
              onClick={clearCalendarSearch}
              title="Clear search"
              type="button"
            >
              <X aria-hidden="true" size={15} />
            </button>
          ) : null}
        </form>
        <button
          aria-label="Refresh events"
          className="gm-icon-button"
          onClick={() => setCalendarRefreshNonce((nonce) => nonce + 1)}
          title="Refresh"
          type="button"
        >
          <RotateCw aria-hidden="true" size={15} />
        </button>
        <button
          type="button"
          className="pa-btn"
          aria-pressed={calendarView === "schedule"}
          onClick={() => changeCalendarView("schedule")}
        >
          Schedule
        </button>
        {calendarView === "day" && (
          <button
            type="button"
            className="pa-btn cal-ask"
            onClick={() => onAsk(safeCalendarAnchor(calendarAnchorDate))}
          >
            <Sparkles size={16} />
            Ask about this day
          </button>
        )}
        {canEditCalendar && (
          <button type="button" className="pa-btn pa-secondary" onClick={() => openCalendarCreate()}>
            <Plus size={16} />
            New event
          </button>
        )}
      </div>
      {calendarPopoverPosition ? (
        <>
          <div className="cal-popover-backdrop" onClick={closeCalendarPopover} />
          <div
            aria-label="Event details"
            className="cal-popover"
            role="dialog"
            style={{ left: calendarPopoverPosition.x, top: calendarPopoverPosition.y }}
          >
            <div className="cal-popover-actions">
              {canEditCalendar && activeCalendarEvent?.html_link && (
                <a
                  href={activeCalendarEvent.html_link}
                  className="gm-icon-button"
                  target="_blank"
                  rel="noopener noreferrer"
                  title="Edit in Google Calendar"
                  aria-label="Edit event"
                >
                  <Pencil size={16} />
                </a>
              )}
              {canEditCalendar && activeCalendarEvent ? (
                calendarDeleteArmed ? (
                  <button
                    className="cal-delete-confirm"
                    disabled={calendarActionBusy}
                    onClick={() => void runCalendarDelete()}
                    type="button"
                  >
                    Delete event?
                  </button>
                ) : (
                  <button
                    aria-label="Delete event"
                    className="gm-icon-button"
                    onClick={() => setCalendarDeleteArmed(true)}
                    title="Delete"
                    type="button"
                  >
                    <Trash2 aria-hidden="true" size={15} />
                  </button>
                )
              ) : null}
              {activeCalendarEvent?.html_link ? (
                <a
                  aria-label="Open in Google Calendar"
                  className="gm-icon-button"
                  href={activeCalendarEvent.html_link}
                  rel="noreferrer noopener"
                  target="_blank"
                  title="Open in Google Calendar"
                >
                  <ExternalLink aria-hidden="true" size={15} />
                </a>
              ) : null}
              <button
                aria-label="Close"
                className="gm-icon-button"
                onClick={closeCalendarPopover}
                title="Close"
                type="button"
              >
                <X aria-hidden="true" size={15} />
              </button>
            </div>
            {calendarDetailLoading || !activeCalendarEvent ? (
              <div className="loading-state">
                <div className="loading-line" />
                <div className="loading-line short" />
              </div>
            ) : (
              <>
                <div className="cal-popover-head">
                  <span
                    className="cal-popover-swatch"
                    style={{ background: calendarDisplayColor(activeCalendarEvent.calendar_id) }}
                  />
                  <div>
                    <h4 className="cal-popover-title">{activeCalendarEvent.title}</h4>
                    <p className="cal-popover-when">
                      {formatCalendarEventDate(
                        activeCalendarEvent.start,
                        activeCalendarEvent.end,
                        activeCalendarEvent.is_all_day,
                        "detail",
                      )}
                    </p>
                    {activeCalendarEvent.recurrence.length ? (
                      <p className="cal-popover-recurrence">Repeats · {activeCalendarEvent.recurrence[0]}</p>
                    ) : null}
                  </div>
                </div>
                {activeCalendarEvent.hangout_link ? (
                  <a
                    className="cal-meet-button"
                    href={activeCalendarEvent.hangout_link}
                    rel="noreferrer noopener"
                    target="_blank"
                  >
                    <Video aria-hidden="true" size={16} />
                    <span>Join with {activeCalendarEvent.conference_label ?? "Google Meet"}</span>
                  </a>
                ) : null}
                {activeCalendarEvent.location ? (
                  <div className="cal-popover-row">
                    <MapPin aria-hidden="true" className="cal-popover-icon" size={16} />
                    <span>{activeCalendarEvent.location}</span>
                  </div>
                ) : null}
                {activeCalendarEvent.description ? (
                  <div className="cal-popover-row">
                    <AlignLeft aria-hidden="true" className="cal-popover-icon" size={16} />
                    <span className="cal-popover-description">{activeCalendarEvent.description}</span>
                  </div>
                ) : null}
                {activeCalendarEvent.attendees.length ? (
                  <div className="cal-popover-row">
                    <Users aria-hidden="true" className="cal-popover-icon" size={16} />
                    <div className="cal-popover-guests">
                      <p className="cal-popover-guest-count">
                        {activeCalendarEvent.attendees.length} guest
                        {activeCalendarEvent.attendees.length === 1 ? "" : "s"}
                      </p>
                      {activeCalendarEvent.attendees.map((attendee) => (
                        <div
                          className="cal-attendee"
                          key={`${attendee.email ?? attendee.name ?? "guest"}-${attendee.response_status ?? ""}`}
                        >
                          <span className="cal-attendee-avatar">
                            {(attendee.name ?? attendee.email ?? "?").slice(0, 1).toUpperCase()}
                          </span>
                          <span className="cal-attendee-copy">
                            <span className="cal-attendee-name">{attendee.name ?? attendee.email}</span>
                            <span className="cal-attendee-meta">
                              {[attendee.organizer ? "Organizer" : null, calendarRsvpLabel(attendee.response_status)]
                                .filter(Boolean)
                                .join(" · ")}
                            </span>
                          </span>
                        </div>
                      ))}
                    </div>
                  </div>
                ) : null}
                <div className="cal-popover-row">
                  <CalendarDays aria-hidden="true" className="cal-popover-icon" size={16} />
                  <span>
                    {calendars.find((entry) => entry.id === activeCalendarEvent.calendar_id)?.summary ??
                      activeCalendarEvent.calendar_id}
                  </span>
                </div>
                {canEditCalendar && activeCalendarEvent.attendees.some((attendee) => attendee.self) ? (
                  <div className="cal-rsvp-row">
                    <span className="cal-rsvp-label">Going?</span>
                    {(
                      [
                        { value: "accepted", label: "Yes" },
                        { value: "tentative", label: "Maybe" },
                        { value: "declined", label: "No" },
                      ] as const
                    ).map((option) => (
                      <button
                        className={`cal-rsvp-pill ${
                          activeCalendarEvent.attendees.find((attendee) => attendee.self)?.response_status ===
                          option.value
                            ? "active"
                            : ""
                        }`}
                        disabled={calendarActionBusy}
                        key={option.value}
                        onClick={() => void runCalendarRsvp(option.value)}
                        type="button"
                      >
                        {option.label}
                      </button>
                    ))}
                  </div>
                ) : null}
              </>
            )}
          </div>
        </>
      ) : null}

      {calendarCreatePrefill ? (
        <CalendarCreateDialog
          calendars={calendars}
          defaultCalendarId={calendarPrimaryId}
          key={`${calendarCreatePrefill.startIso}-${calendarCreatePrefill.allDay}`}
          onClose={() => setCalendarCreatePrefill(null)}
          onSaved={(message) => {
            setCalendarCreatePrefill(null);
            setCalendarBusyText(message);
            setCalendarRefreshNonce((nonce) => nonce + 1);
          }}
          prefill={calendarCreatePrefill}
        />
      ) : null}
    </section>
  );
}
