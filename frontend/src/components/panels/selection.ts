import type {
  CalendarEventDetail,
  DriveFileSummary,
  DriveFileDetail,
  GmailThreadSummary,
  GmailThreadDetail,
  GmailThreadMessage,
} from "../../types";
import { truncateText } from "./format";

export function buildThreadSelectionItem(
  thread: GmailThreadSummary | GmailThreadDetail,
  detail?: GmailThreadDetail,
): Record<string, unknown> {
  return {
    kind: "gmail.thread",
    id: thread.id,
    subject: detail?.subject ?? thread.subject,
    sender: "sender" in thread ? thread.sender : thread.messages[thread.messages.length - 1]?.sender,
    snippet: detail?.snippet ?? thread.snippet,
    date: "messages" in thread ? thread.messages[thread.messages.length - 1]?.date : thread.date,
    message_count: detail?.message_count ?? thread.message_count,
    participants: detail?.participants ?? thread.participants,
    messages: detail
      ? detail.messages.slice(-3).map((message) => ({
          id: message.id,
          sender: message.sender,
          date: message.date,
          snippet: truncateText(message.snippet, 180),
          body: truncateText(message.body || message.snippet, 600),
        }))
      : undefined,
  };
}

export function buildMessageSelectionItem(
  thread: GmailThreadDetail,
  message: GmailThreadMessage,
): Record<string, unknown> {
  return {
    kind: "gmail.message",
    id: message.id,
    thread_id: thread.id,
    subject: message.subject ?? thread.subject,
    sender: message.sender,
    from: message.sender,
    to: message.to,
    date: message.date,
    snippet: truncateText(message.snippet, 220),
    body: truncateText(message.body || message.snippet, 1200),
  };
}

export function buildCalendarEventSelectionItem(event: CalendarEventDetail): Record<string, unknown> {
  return {
    kind: "calendar.event",
    id: event.id,
    calendar_id: event.calendar_id,
    title: event.title,
    start: event.start,
    end: event.end,
    is_all_day: event.is_all_day,
    location: event.location,
    description: truncateText(event.description, 600),
    attendee_count: event.attendee_count,
    attendees: event.attendees.slice(0, 6).map((attendee) => ({
      name: attendee.name,
      email: attendee.email,
      response_status: attendee.response_status,
    })),
    hangout_link: event.hangout_link,
    recurrence: event.recurrence,
  };
}

export function buildDriveFileSelectionItem(file: DriveFileSummary | DriveFileDetail): Record<string, unknown> {
  return {
    kind: "drive.file",
    id: file.id,
    name: file.name,
    mime_type: file.mime_type,
    modified_time: file.modified_time,
    size_bytes: file.size_bytes,
    owner_name: file.owner_name,
    owner_email: file.owner_email,
    is_folder: file.is_folder,
    shared: file.shared,
    starred: file.starred,
    parent_ids: file.parent_ids,
    preview_link: file.preview_link,
    web_view_link: file.web_view_link,
  };
}
