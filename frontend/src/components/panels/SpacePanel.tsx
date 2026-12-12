import { Fragment, type ReactNode } from "react";
import { ArrowLeft, Send, Paperclip } from "lucide-react";
import { isSameLocalDay, formatCalendarClockTime } from "./CalendarPanel";
import { genericPanelString as field, type PanelModel } from "./useWorkspacePanels";
import { Avatar, LinkOut, SearchBar } from "./PanelTools";

function formatChatDayLabel(value: Date): string {
  const today = new Date();
  if (isSameLocalDay(value, today)) {
    return "Today";
  }
  const yesterday = new Date(today);
  yesterday.setDate(today.getDate() - 1);
  if (isSameLocalDay(value, yesterday)) {
    return "Yesterday";
  }
  return value.toLocaleDateString(undefined, { weekday: "long", month: "long", day: "numeric" });
}

// Chat message bodies arrive as plain text, so links need to be made clickable
// without a full Markdown renderer (which would reinterpret the text). Only
// http(s) URLs are linked, so no javascript:/data: scheme can reach an href.
const CHAT_URL_PATTERN = /https?:\/\/[^\s]+/g;
const CHAT_URL_EXACT = /^https?:\/\/\S+$/;

function isHttpUrl(value: string): boolean {
  return CHAT_URL_EXACT.test(value);
}

// A matched URL can swallow trailing sentence punctuation or an unbalanced
// closing paren; split those off so they render as text, not part of the link.
function splitUrlTrailing(url: string): [string, string] {
  let end = url.length;
  while (end > 0 && ".,;:!?".includes(url[end - 1])) {
    end -= 1;
  }
  while (end > 0 && url[end - 1] === ")") {
    const slice = url.slice(0, end);
    const opens = (slice.match(/\(/g) || []).length;
    const closes = (slice.match(/\)/g) || []).length;
    if (closes <= opens) break;
    end -= 1;
  }
  return [url.slice(0, end), url.slice(end)];
}

function renderTextWithLinks(text: string): ReactNode {
  const nodes: ReactNode[] = [];
  const pattern = new RegExp(CHAT_URL_PATTERN);
  let lastIndex = 0;
  let linkKey = 0;
  let match: RegExpExecArray | null;
  while ((match = pattern.exec(text)) !== null) {
    if (match.index > lastIndex) {
      nodes.push(text.slice(lastIndex, match.index));
    }
    const [url, trailing] = splitUrlTrailing(match[0]);
    nodes.push(
      <a href={url} key={`lnk-${linkKey++}`} rel="noreferrer noopener" target="_blank">
        {url}
      </a>,
    );
    if (trailing) nodes.push(trailing);
    lastIndex = match.index + match[0].length;
  }
  if (lastIndex < text.length) {
    nodes.push(text.slice(lastIndex));
  }
  return nodes;
}

export function SpacePanel({ model: m }: { model: PanelModel }) {
  const { genericPanel: p, chatActiveSpaceName, chatSpaceFeed: feed } = m;
  if (!p.activeItem)
    return (
      <div className="pb-scroll">
        <SearchBar
          refresh={m.refreshGenericPanel}
          label="Search spaces"
          value={m.chatSearchDraft}
          change={m.setChatSearchDraft}
          submit={(query) => m.setGenericPanel((current) => ({ ...current, query }))}
        />
        {p.loading ? (
          <p>Loading spaces…</p>
        ) : !p.rows.length ? (
          <p>No conversations found</p>
        ) : (
          [m.chatDmSpaces, m.chatGroupSpaces].map(
            (rows, i) =>
              rows.length > 0 && (
                <div key={i} className="pb-list">
                  <p>{i ? "Spaces" : "Direct messages"}</p>
                  {rows.map((row) => {
                    const title = field(row, "display_name") || "Conversation";
                    return (
                      <button className="pb-main" key={row.id} onClick={() => m.openChatSpace(row)}>
                        <Avatar name={title} />
                        {title}
                      </button>
                    );
                  })}
                </div>
              ),
          )
        )}
      </div>
    );
  return (
    <>
      <header className="pb-space">
        <button aria-label="Back to spaces" onClick={m.closeItem}>
          <ArrowLeft size={18} />
        </button>
        <Avatar name={chatActiveSpaceName} />
        <div className="pb-grow">
          <strong>{chatActiveSpaceName}</strong>
          <small>
            {feed && feed.members.length + " members"}
            {p.activeItem.history_state === "HISTORY_ON" && " · History is on"}
          </small>
        </div>
        <LinkOut label="Open in Google Chat" href={field(p.activeItem, "space_uri")} />
      </header>
      <div className="pb-feed" ref={m.chatFeedScrollRef}>
        {m.chatSpaceLoading ? (
          <p>Loading messages…</p>
        ) : feed && !feed.messages.length ? (
          <p>No messages yet</p>
        ) : (
          feed?.messages.map((message, i) => {
            const sender = message.sender_name || "Member";
            const time = message.create_time && new Date(message.create_time);
            const prev = feed.messages[i - 1]?.create_time;
            return (
              <Fragment key={message.id || i}>
                {time && (!prev || !isSameLocalDay(time, new Date(prev))) && (
                  <small>{formatChatDayLabel(time)}</small>
                )}
                <div className={message.is_self ? "pb-self" : "pb-message"}>
                  {!message.is_self && <Avatar name={sender} />}
                  <div className="pb-grow">
                    {!message.is_self && (
                      <div className="pb-sender">
                        {sender} <small>{time && formatCalendarClockTime(time)}</small>
                      </div>
                    )}
                    {message.is_forwarded && <small>Forwarded</small>}
                    {message.quoted_text && <blockquote>{renderTextWithLinks(message.quoted_text)}</blockquote>}
                    {message.text && renderTextWithLinks(message.text)}
                    {message.attachment_names.map((n, j) => (
                      <small key={j}>
                        <Paperclip size={13} /> {n}
                      </small>
                    ))}
                    {message.link_labels.map((n, j) =>
                      isHttpUrl(n) ? (
                        <LinkOut key={j} href={n} label={n}>
                          {n}
                        </LinkOut>
                      ) : (
                        <small key={j}>{n}</small>
                      ),
                    )}
                  </div>
                </div>
              </Fragment>
            );
          })
        )}
      </div>
      <form
        className="pb-send"
        onSubmit={(e) => {
          e.preventDefault();
          void m.runChatSend();
        }}
      >
        <input
          className="pb-grow"
          aria-label={`Message ${chatActiveSpaceName}`}
          placeholder={`Message ${chatActiveSpaceName}`}
          value={m.chatComposerDraft}
          onChange={(e) => m.setChatComposerDraft(e.target.value)}
          disabled={m.chatSendBusy}
        />
        <button
          aria-label="Send message"
          disabled={!m.chatComposerDraft.trim() || m.chatSendBusy || m.chatSpaceLoading}
        >
          <Send size={17} />
        </button>
      </form>
    </>
  );
}
