"""Gmail scanner for the Actions tab (feat/actions-tab).

Runs in a FastAPI BackgroundTasks worker (the endpoint resolves the user and
acquires the scan lease; this module assumes the lease is held and releases it).

Reliability (plan §3): windowed `[since-overlap, now]`, fully paginated, threads
processed **oldest-first by Gmail internalDate** (never the spoofable Date
header), classified in batches, and the watermark (`processed_through`) advances
only through the **contiguous succeeded prefix** — a failed/missing batch stops
advancement so nothing is skipped on the next scan. Promotions/Social category
mail is pre-filtered into a single low-priority digest (never N pills).
"""

from __future__ import annotations

import json
import logging
import re
from collections.abc import Mapping
from datetime import UTC, datetime

from backend.api.panels import (
    _current_access_token,
    _run_panel_gws,
    _run_panel_gws_with_token,
    _thread_detail,
)
from backend.core.action_classifier import (
    ClassifierMessage,
    ClassifierThread,
    ThreadScanOut,
    classify_threads,
)
from backend.models.schemas import GmailThreadDetail, GmailThreadMessage
from backend.persistence import action_items as store
from backend.services.usage import usage

logger = logging.getLogger(__name__)

SOURCE = "gmail"
FIRST_RUN_DAYS = 5
OVERLAP_SECONDS = 120
LIST_PAGE_SIZE = 50
LIST_PAGE_CEILING = 8          # cap candidate collection at ~400 threads/scan
MAX_THREADS_PER_SCAN = 120     # cover a full 5-day window in one pass; oldest-first
CLASSIFY_BATCH_SIZE = 1        # one thread per LLM call: sequential, nothing dropped to batching
BULK_LABELS = {"CATEGORY_PROMOTIONS", "CATEGORY_SOCIAL"}
RETENTION_DAYS = 30            # pills (pending or completed) are kept this long, then purged

_EMAIL_RE = re.compile(r"<([^>]+)>")


# --- small helpers ----------------------------------------------------------

def _now_ms() -> int:
    return int(datetime.now(UTC).timestamp() * 1000)


def _email_of(header: str | None) -> str:
    if not header:
        return ""
    match = _EMAIL_RE.search(header)
    return (match.group(1) if match else header).strip().lower()


def _internal_ms(msg: GmailThreadMessage) -> int:
    try:
        return int(msg.internal_date) if msg.internal_date else 0
    except (TypeError, ValueError):
        return 0


def _thread_internal_ms(detail: GmailThreadDetail) -> int:
    return max((_internal_ms(m) for m in detail.messages), default=0)


def _is_unread(detail: GmailThreadDetail) -> bool:
    return any("UNREAD" in (m.label_ids or []) for m in detail.messages)


def _is_bulk(detail: GmailThreadDetail) -> bool:
    # Gmail's own Promotions/Social categories are the reliable bulk signal. A
    # List-Unsubscribe header is NOT: forums, updates and many transactional
    # senders set it too, so keying on it swept real mail into the digest.
    return any(
        label in BULK_LABELS
        for m in detail.messages
        for label in (m.label_ids or [])
    )


def _user_addresses(user_id: str, primary_email: str) -> set[str]:
    """The user's own send addresses (primary + Gmail sendAs aliases). Used with
    the SENT label to decide which messages the user sent (plan §2, P-a)."""
    addresses = {primary_email.strip().lower()} if primary_email else set()
    try:
        payload = _run_panel_gws(
            user_id,
            ["gmail", "users", "settings", "sendAs", "list", "--params", json.dumps({"userId": "me"})],
        )
        for entry in payload.get("sendAs", []) or []:
            if isinstance(entry, Mapping):
                addr = str(entry.get("sendAsEmail") or "").strip().lower()
                if addr:
                    addresses.add(addr)
    except Exception:  # best-effort; SENT label still covers the common case
        logger.debug("sendAs alias lookup failed for %s", user_id, exc_info=True)
    return addresses


def _from_is_user(msg: GmailThreadMessage, addresses: set[str]) -> bool:
    if "SENT" in (msg.label_ids or []):
        return True
    return _email_of(msg.sender) in addresses


def _find_message(detail: GmailThreadDetail, message_id: str) -> GmailThreadMessage | None:
    return next((m for m in detail.messages if m.id == message_id), None)


def _to_classifier_thread(detail: GmailThreadDetail, addresses: set[str]) -> ClassifierThread:
    messages = [
        ClassifierMessage(
            message_id=m.id,
            from_is_user=_from_is_user(m, addresses),
            sender=m.sender,
            date=m.date or "",
            excerpt=(m.body or m.snippet or ""),
        )
        for m in detail.messages
    ]
    # existing_obligations is filled in by the scan loop (it needs user_id).
    return ClassifierThread(
        thread_id=detail.id,
        subject=detail.subject,
        messages=messages,
        existing_obligations=[],
    )


def _reply_draft(detail: GmailThreadDetail, anchor: GmailThreadMessage, body: str | None) -> dict:
    to_addr = _email_of(anchor.reply_to or anchor.sender)
    subject = detail.subject or ""
    if subject and not subject.lower().startswith("re:"):
        subject = f"Re: {subject}"
    return {
        "to": [to_addr] if to_addr else [],
        "cc": [],
        "bcc": [],
        "subject": subject,
        "body": body or "",
        "in_reply_to": anchor.rfc_message_id,
        "references": anchor.references or anchor.rfc_message_id,
    }


# --- applying classifier results -------------------------------------------

def _apply_result(
    user_id: str, detail: GmailThreadDetail, result: ThreadScanOut, addresses: set[str]
) -> int:
    """Persist one thread's classification. Returns the number of pending items
    created/refreshed (for the scan's found_count)."""
    thread_internal = str(_thread_internal_ms(detail))

    if result.disposition == "announcement":
        # Only surface unread FYIs so a 5-day backfill doesn't resurface
        # everything the user already read.
        if not _is_unread(detail):
            return 0
        latest = detail.messages[-1] if detail.messages else None
        anchor_id = latest.id if latest else thread_internal
        source_key = f"{detail.id}:{anchor_id}:announcement"
        if (existing := store.get_by_key(user_id, SOURCE, source_key)) and existing["status"] == "completed":
            return 0
        store.upsert_obligation(
            user_id=user_id, source=SOURCE, source_key=source_key, thread_id=detail.id,
            anchor_message_id=anchor_id, fingerprint="announcement", kind="announcement",
            title=detail.subject or result.title or "(no subject)", summary=result.summary,
            urgency=result.urgency, context={"snippet": (latest.snippet if latest else "")},
            ai_draft=None, default_draft=None, source_last_ts=thread_internal,
        )
        return 1

    count = 0
    for ob in result.obligations:
        anchor = _find_message(detail, ob.anchor_message_id) or (detail.messages[-1] if detail.messages else None)
        if anchor is None:
            continue
        source_key = f"{detail.id}:{ob.anchor_message_id}:{ob.fingerprint}"

        # Conservative resolution (plan §2, B5): only reply_needed auto-completes,
        # and only when the user themselves answered THIS ask. action_needed never.
        if ob.kind == "reply_needed" and ob.resolved:
            existing = store.get_by_key(user_id, SOURCE, source_key)
            if existing and existing["status"] == "pending":
                store.mark_completed(existing["id"], reason="tackled")
            continue  # don't surface an already-handled ask as new

        existing = store.get_by_key(user_id, SOURCE, source_key)
        if existing and existing["status"] == "completed":
            continue  # leave handled asks alone (a genuinely new ask is a new key)

        default_draft = _reply_draft(detail, anchor, ob.suggested_reply) if ob.kind == "reply_needed" else None
        context = {
            "snippet": anchor.snippet or "",
            "sender": anchor.sender,
            "suggested_steps": ob.suggested_steps,
        }
        store.upsert_obligation(
            user_id=user_id, source=SOURCE, source_key=source_key, thread_id=detail.id,
            anchor_message_id=ob.anchor_message_id, fingerprint=ob.fingerprint, kind=ob.kind,
            title=detail.subject or "(no subject)", summary=ob.summary, urgency=ob.urgency,
            context=context, ai_draft=ob.suggested_reply, default_draft=default_draft,
            source_last_ts=thread_internal,
        )
        count += 1
    return count


# --- scan entry point -------------------------------------------------------


class ScanLeaseLost(RuntimeError):
    """Raised when a scan can no longer prove ownership of its lease."""


def _renew_or_raise(user_id: str, lease_started_at: str) -> None:
    if not store.renew_scan_lease(user_id, SOURCE, lease_started_at):
        raise ScanLeaseLost("scan lease expired or was replaced")


def run_scan_work(user_id: str, user_email: str, lease_started_at: str) -> None:
    """Run a full scan. Assumes the (user, gmail) scan lease is already held;
    always releases it. Advances the watermark only through the contiguous
    succeeded prefix; on failure it records the error and does not advance past
    the failure."""
    found = 0
    all_ok = True
    error: str | None = None
    try:
        _renew_or_raise(user_id, lease_started_at)
        store.purge_stale_action_items(RETENTION_DAYS)
        scan = store.get_scan(user_id, SOURCE)
        prev = scan.get("processed_through") if scan else None
        remaining = usage(user_id, require_budget=True)["remaining"]
        limited = remaining is not None
        resource = "messages" if limited else "threads"
        size = min(10, remaining) if limited else LIST_PAGE_SIZE
        days = 2 if limited else FIRST_RUN_DAYS
        since_ms = int(prev) if prev else _now_ms() - days * 86_400_000
        query_epoch_s = max(0, since_ms // 1000 - (0 if limited else OVERLAP_SECONDS))
        query = f"after:{query_epoch_s}"

        token = _current_access_token(user_id)
        _renew_or_raise(user_id, lease_started_at)

        # 1) collect candidate thread ids in the window (bounded pagination)
        ids: list[str] = []
        page_token: str | None = None
        for _ in range(1 if limited else LIST_PAGE_CEILING):
            _renew_or_raise(user_id, lease_started_at)
            params: dict = {"userId": "me", "maxResults": size, "labelIds": ["INBOX"], "q": query}
            if page_token:
                params["pageToken"] = page_token
            listing = _run_panel_gws(user_id, ["gmail", "users", resource, "list", "--params", json.dumps(params)])
            _renew_or_raise(user_id, lease_started_at)
            for item in listing.get(resource, []) or []:
                if isinstance(item, Mapping) and item.get("id"):
                    ids.append(str(item["id"]))
            page_token = listing.get("nextPageToken") or None
            if not page_token:
                break

        # 2) fetch full thread detail
        details: list[GmailThreadDetail] = []
        for tid in ids[:size] if limited else ids:
            try:
                _renew_or_raise(user_id, lease_started_at)
                payload = _run_panel_gws_with_token(
                    ["gmail", "users", resource, "get", "--params",
                     json.dumps({"userId": "me", "id": tid, "format": "full"})],
                    token,
                )
                _renew_or_raise(user_id, lease_started_at)
                if limited:
                    # Do not expand a single qualifying message into an entire
                    # conversation (possibly much older than the scan window).
                    payload = {"id": payload["threadId"], "messages": [payload]}
                details.append(_thread_detail(user_id, payload))
            except ScanLeaseLost:
                raise
            except Exception as exc:
                raise RuntimeError(
                    "one or more thread detail fetches failed; refusing to advance watermark"
                ) from exc

        addresses = _user_addresses(user_id, user_email)

        # 3) bulk pre-filter (digest, never per-item pills)
        nonbulk = [d for d in details if not _is_bulk(d)]
        bulk_count = len(details) - len(nonbulk)

        # 4) oldest-first by internalDate; bound work per scan
        nonbulk.sort(key=_thread_internal_ms)
        capped = len(nonbulk) > MAX_THREADS_PER_SCAN
        selected = nonbulk[:MAX_THREADS_PER_SCAN]

        # 5) classify in ascending batches; advance the watermark only through the
        #    unbroken classified prefix. A thread the model skips is retried next
        #    scan (watermark held) rather than treated as a hard error.
        committed_through = since_ms
        prefix_intact = True
        for start in range(0, len(selected), CLASSIFY_BATCH_SIZE):
            _renew_or_raise(user_id, lease_started_at)
            batch = selected[start:start + CLASSIFY_BATCH_SIZE]
            cthreads: list[ClassifierThread] = []
            for index, d in enumerate(batch):
                existing = [
                    {"fingerprint": o.get("fingerprint"), "kind": o.get("kind"), "summary": o.get("summary")}
                    for o in store.list_open_obligations_for_thread(user_id, SOURCE, d.id)
                ]
                ct = _to_classifier_thread(d, addresses)
                # Batch-local id — robust against the model mangling long Gmail ids.
                ct.thread_id = str(index)
                ct.existing_obligations = existing
                cthreads.append(ct)
            try:
                usage(user_id, charge=True)
                results = classify_threads(cthreads)
                _renew_or_raise(user_id, lease_started_at)
            except ScanLeaseLost:
                raise
            except Exception as exc:
                all_ok = False
                error = f"classification failed: {type(exc).__name__}: {exc}"
                logger.warning("action scan: %s", error)
                break  # provider failure: stop; watermark stays at the prefix
            by_index = {r.thread_id: r for r in results}
            for index, d in enumerate(batch):  # ascending order
                result = by_index.get(str(index))
                if result is None:
                    # The model skipped this thread. Hold the watermark so it's
                    # retried next scan, but keep surfacing the rest (not an error).
                    prefix_intact = False
                    continue
                found += _apply_result(user_id, d, result, addresses)
                if prefix_intact:
                    committed_through = max(committed_through, _thread_internal_ms(d))

        # 6) bulk digest (one stable, time-bucketed row)
        if bulk_count > 0 and all_ok:
            today = datetime.now(UTC).strftime("%Y-%m-%d")
            store.upsert_obligation(
                user_id=user_id, source=SOURCE, source_key=f"bulk_digest:{today}", thread_id=None,
                anchor_message_id=None, fingerprint=f"bulk_digest:{today}", kind="bulk_digest",
                title="Promotions & newsletters", summary=f"{bulk_count} promotional/newsletter messages",
                urgency="low", context={"count": bulk_count}, ai_draft=None, default_draft=None,
                source_last_ts=str(_now_ms()),
            )
            found += 1

        # 7) advance watermark. If the whole window was covered without failure
        #    and we were not capped, jump to the newest fetched message so an
        #    all-read / all-bulk window still advances; otherwise only through
        #    the contiguous succeeded prefix.
        if all_ok and prefix_intact and not capped:
            committed_through = max([committed_through, *(_thread_internal_ms(d) for d in details)])
        _renew_or_raise(user_id, lease_started_at)
        if not store.advance_watermark(
            user_id, SOURCE, str(committed_through), lease_started_at=lease_started_at
        ):
            raise ScanLeaseLost("scan lease was replaced before watermark advancement")
    except Exception as exc:  # noqa: BLE001 — scan must always release the lease
        all_ok = False
        error = f"{type(exc).__name__}: {exc}"
        logger.exception("action scan crashed for %s", user_id)
    finally:
        store.release_scan(
            user_id, SOURCE,
            lease_started_at=lease_started_at,
            status="idle" if all_ok else "error",
            error=None if all_ok else error,
            found_count=found,
        )


def derive_thread_actions(user_id: str, user_email: str, thread_id: str) -> None:
    """Classify a single thread on demand (the Gmail reader's 'derive on the
    fly') and upsert its obligations — the same per-thread logic as a scan,
    scoped to one thread. Best-effort: failures are swallowed (the caller just
    finds no item)."""
    try:
        token = _current_access_token(user_id)
        payload = _run_panel_gws_with_token(
            ["gmail", "users", "threads", "get", "--params",
             json.dumps({"userId": "me", "id": thread_id, "format": "full"})],
            token,
        )
        detail = _thread_detail(user_id, payload)
    except Exception:
        logger.warning("derive_thread_actions: fetch failed for %s", thread_id, exc_info=True)
        return
    if _is_bulk(detail):
        return  # don't turn promotions into actions
    addresses = _user_addresses(user_id, user_email)
    existing = [
        {"fingerprint": o.get("fingerprint"), "kind": o.get("kind"), "summary": o.get("summary")}
        for o in store.list_open_obligations_for_thread(user_id, SOURCE, detail.id)
    ]
    ct = _to_classifier_thread(detail, addresses)
    ct.thread_id = "0"
    ct.existing_obligations = existing
    usage(user_id, charge=True)
    try:
        results = classify_threads([ct])
    except Exception:
        logger.warning("derive_thread_actions: classify failed for %s", thread_id, exc_info=True)
        return
    if results:
        _apply_result(user_id, detail, results[0], addresses)
