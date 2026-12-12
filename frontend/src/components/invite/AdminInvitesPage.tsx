import { useCallback, useEffect, useState } from "react";
import { MoreHorizontal, Plus } from "lucide-react";

import {
  allowTombstoneAccount,
  fetchOperatorInvites,
  fetchOperatorPeople,
  fetchOperatorStats,
  manageOperatorPerson,
  RequestError,
  revokeOperatorInvite,
} from "../../api";
import type {
  OperatorCreateInviteResponse,
  OperatorInviteItem,
  OperatorPersonItem,
  OperatorStats,
} from "../../types";
import { formatIstCreatedDate, formatIstShortDate, formatIstWeekdayDate } from "./inviteUtils";
import {
  DisablePersonDialog,
  InviteReadyDialog,
  NewInviteDialog,
  ResetLinkDialog,
} from "./OperatorDialogs";
import "./invite.css";

const INVITE_LINKS_KEY = "gwiz.operator_invite_links";

function readSavedLinks(): Record<string, string> {
  try {
    const raw = sessionStorage.getItem(INVITE_LINKS_KEY);
    return raw ? (JSON.parse(raw) as Record<string, string>) : {};
  } catch {
    return {};
  }
}

function saveLinkForInvite(id: string, link: string): Record<string, string> {
  const current = readSavedLinks();
  const next = { ...current, [id]: link };
  try {
    sessionStorage.setItem(INVITE_LINKS_KEY, JSON.stringify(next));
  } catch {
    // Storage may be unavailable.
  }
  return next;
}

const INVITE_STATUS_BADGE: Record<OperatorInviteItem["status"], { label: string; tone: string }> = {
  open: { label: "Open", tone: "ok" },
  used: { label: "Used", tone: "info" },
  expired: { label: "Expired", tone: "muted" },
  revoked: { label: "Revoked", tone: "err" },
};

const PERSON_STATUS_BADGE: Record<OperatorPersonItem["status"], { label: string; tone: string }> = {
  active: { label: "Active", tone: "ok" },
  limit_reached: { label: "Limit reached", tone: "warn" },
  disabled: { label: "Disabled", tone: "muted" },
  deleted_blocked: { label: "Sign-up blocked", tone: "err" },
};

type AdminInvitesPageProps = {
  dailyLimit?: number;
  newInviteTriggerNonce?: number;
};

export function AdminInvitesPage({
  dailyLimit = 30,
  newInviteTriggerNonce = 0,
}: AdminInvitesPageProps) {
  const [stats, setStats] = useState<OperatorStats | null>(null);
  const [invites, setInvites] = useState<OperatorInviteItem[]>([]);
  const [people, setPeople] = useState<OperatorPersonItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [linksById, setLinksById] = useState<Record<string, string>>(readSavedLinks);
  const [copiedInviteId, setCopiedInviteId] = useState<string | null>(null);
  const [openMenuId, setOpenMenuId] = useState<string | null>(null);

  const [newDialogOpen, setNewDialogOpen] = useState(false);
  const [readyDialog, setReadyDialog] = useState<{
    label: string;
    result: OperatorCreateInviteResponse;
  } | null>(null);
  const [resetDialog, setResetDialog] = useState<{ userId: string; link: string } | null>(null);
  const [disableTarget, setDisableTarget] = useState<OperatorPersonItem | null>(null);
  const [disableError, setDisableError] = useState("");

  const loadAll = useCallback(async () => {
    setError(null);
    try {
      const [statsRes, invitesRes, peopleRes] = await Promise.all([
        fetchOperatorStats(),
        fetchOperatorInvites(),
        fetchOperatorPeople(),
      ]);
      setStats(statsRes);
      setInvites(invitesRes);
      setPeople(peopleRes);
    } catch (err) {
      setError(
        err instanceof RequestError ? err.message : "Couldn’t load invites and people.",
      );
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadAll();
  }, [loadAll]);

  useEffect(() => {
    if (newInviteTriggerNonce > 0) {
      setNewDialogOpen(true);
    }
  }, [newInviteTriggerNonce]);

  useEffect(() => {
    if (!openMenuId) return undefined;
    const handleMouseDown = (event: MouseEvent) => {
      const target = event.target as Element | null;
      if (!target?.closest?.(".inv-menu-wrap")) {
        setOpenMenuId(null);
      }
    };
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        setOpenMenuId(null);
      }
    };
    document.addEventListener("mousedown", handleMouseDown);
    document.addEventListener("keydown", handleKeyDown);
    return () => {
      document.removeEventListener("mousedown", handleMouseDown);
      document.removeEventListener("keydown", handleKeyDown);
    };
  }, [openMenuId]);

  const handleCopyInviteLink = async (invite: OperatorInviteItem) => {
    const link = linksById[invite.id];
    if (!link) {
      setError("This link can only be copied right after creation. Revoke it and create a new invite if needed.");
      return;
    }
    try {
      await navigator.clipboard.writeText(link);
      setCopiedInviteId(invite.id);
      window.setTimeout(
        () => setCopiedInviteId((cur) => (cur === invite.id ? null : cur)),
        1500,
      );
    } catch {
      setError("Couldn’t copy to the clipboard.");
    }
  };

  const handleRevoke = async (inviteId: string) => {
    setOpenMenuId(null);
    setBusyId(inviteId);
    setError(null);
    try {
      await revokeOperatorInvite(inviteId);
      await loadAll();
    } catch (err) {
      setError(err instanceof RequestError ? err.message : "Couldn’t revoke the invite.");
    } finally {
      setBusyId(null);
    }
  };

  const handleResetPassword = async (person: OperatorPersonItem) => {
    setBusyId(person.id);
    setError(null);
    try {
      const res = await manageOperatorPerson(person.id, "reset");
      if (res.link) {
        setResetDialog({ userId: person.user_id || person.email || "user", link: res.link });
      }
    } catch (err) {
      setError(err instanceof RequestError ? err.message : "Couldn’t create a reset link.");
    } finally {
      setBusyId(null);
    }
  };

  const handleConfirmDisable = async () => {
    if (!disableTarget) return;
    setBusyId(disableTarget.id);
    setDisableError("");
    try {
      await manageOperatorPerson(disableTarget.id, "disable");
      setDisableTarget(null);
      await loadAll();
    } catch (err) {
      setDisableError(
        err instanceof RequestError ? err.message : "Couldn’t disable this account.",
      );
    } finally {
      setBusyId(null);
    }
  };

  const handleEnable = async (person: OperatorPersonItem) => {
    setBusyId(person.id);
    setError(null);
    try {
      await manageOperatorPerson(person.id, "enable");
      await loadAll();
    } catch (err) {
      setError(err instanceof RequestError ? err.message : "Couldn’t enable this account.");
    } finally {
      setBusyId(null);
    }
  };

  const handleAllowNewAccount = async (person: OperatorPersonItem) => {
    setBusyId(person.id);
    setError(null);
    try {
      await allowTombstoneAccount(person.id);
      await loadAll();
    } catch (err) {
      setError(err instanceof RequestError ? err.message : "Couldn’t remove the block.");
    } finally {
      setBusyId(null);
    }
  };

  const googleAccountsUsed = stats?.google_accounts ?? 0;
  const googleFillPct = Math.min(100, Math.max(0, googleAccountsUsed));

  return (
    <main aria-label="Invites" className="inv-admin-main">
      <div className="inv-admin-top">
        <h1 className="inv-admin-title">Invites</h1>
        <div className="gw-spacer" />
        <button
          className="gw-btn gw-btn-primary sq inv-admin-new-btn"
          onClick={() => setNewDialogOpen(true)}
          type="button"
        >
          <Plus aria-hidden="true" size={16} strokeWidth={2.2} />
          New invite
        </button>
      </div>

      {error ? (
        <div className="inv-alert sq" role="alert">
          {error}
        </div>
      ) : null}

      <div className="inv-stats-grid">
        <div className="inv-stat-card sq">
          <span className="inv-stat-label">Google accounts connected</span>
          <span className="inv-stat-value">
            {loading ? "—" : googleAccountsUsed}{" "}
            <span className="inv-stat-total">of 100</span>
          </span>
          <span className="inv-stat-track">
            <span className="inv-stat-fill" style={{ width: `${googleFillPct}%` }} />
          </span>
          <span className="inv-stat-hint">Google’s lifetime limit while the app is unverified</span>
        </div>

        <div className="inv-stat-card sq">
          <span className="inv-stat-label">AI requests today</span>
          <span className="inv-stat-value">{loading ? "—" : (stats?.ai_today ?? 0)}</span>
          <span className="inv-stat-hint">
            Invited people: {dailyLimit} a day each. You: no limit.
          </span>
        </div>

        <div className="inv-stat-card sq">
          <span className="inv-stat-label">Open invites</span>
          <span className="inv-stat-value">{loading ? "—" : (stats?.open_invites ?? 0)}</span>
          <span className="inv-stat-hint">Not yet used, not expired</span>
        </div>
      </div>

      <section aria-labelledby="inv-links-heading" className="inv-admin-section">
        <h2 className="inv-admin-h2" id="inv-links-heading">
          Invite links
        </h2>
        <div className="inv-table-card sq">
          <div className="inv-table-head inv-invites-cols">
            <span>For</span>
            <span>Status</span>
            <span>Used</span>
            <span>Expires</span>
            <span>Created</span>
            <span />
          </div>

          {!loading && invites.length === 0 ? (
            <p className="inv-table-empty">No invite links yet. Create one to invite someone.</p>
          ) : (
            invites.map((item) => {
              const badge = INVITE_STATUS_BADGE[item.status];
              const isOpen = item.status === "open";
              const isMuted = item.status === "used";
              const isFaint = item.status === "expired" || item.status === "revoked";
              const isMenuOpen = openMenuId === item.id;
              const expiresLabel =
                item.status === "revoked"
                  ? "—"
                  : item.status === "expired"
                    ? formatIstShortDate(item.expires_at)
                    : formatIstWeekdayDate(item.expires_at);

              return (
                <div
                  className={`inv-table-row inv-invites-cols ${isMuted ? "inv-table-row--muted" : ""} ${isFaint ? "inv-table-row--faint" : ""}`}
                  key={item.id}
                >
                  <span className="inv-cell-strong">{item.label}</span>
                  <span>
                    <span className={`inv-badge inv-badge--${badge.tone}`}>{badge.label}</span>
                  </span>
                  <span style={{ fontVariantNumeric: "tabular-nums" }}>
                    <span className="inv-mobile-label">Used:</span>
                    {item.uses} of {item.max_uses}
                  </span>
                  <span>
                    <span className="inv-mobile-label">Expires:</span>
                    {expiresLabel}
                  </span>
                  <span style={{ color: isFaint ? "inherit" : "var(--muted)" }}>
                    <span className="inv-mobile-label">Created:</span>
                    {formatIstCreatedDate(item.created_at)}
                  </span>
                  <span className="inv-row-actions inv-menu-wrap">
                    {isOpen ? (
                      <>
                        <button
                          className="gw-btn gw-btn-secondary sq inv-row-btn"
                          disabled={busyId === item.id}
                          onClick={() => void handleCopyInviteLink(item)}
                          title={
                            linksById[item.id]
                              ? "Copy invite link"
                              : "Link can only be copied right after creation"
                          }
                          type="button"
                        >
                          {copiedInviteId === item.id ? "Copied" : "Copy link"}
                        </button>
                        <button
                          aria-expanded={isMenuOpen}
                          aria-haspopup="menu"
                          aria-label={`More for ${item.label}`}
                          className="gw-btn gw-btn-ghost sq inv-row-icon-btn"
                          disabled={busyId === item.id}
                          onClick={() => setOpenMenuId((cur) => (cur === item.id ? null : item.id))}
                          type="button"
                        >
                          <MoreHorizontal aria-hidden="true" size={16} strokeWidth={2} />
                        </button>
                        {isMenuOpen ? (
                          <div className="gw-popover-menu sq" role="menu">
                            <button
                              className="gw-popover-menu-item danger sq"
                              onClick={() => void handleRevoke(item.id)}
                              role="menuitem"
                              type="button"
                            >
                              Revoke
                            </button>
                          </div>
                        ) : null}
                      </>
                    ) : null}
                  </span>
                </div>
              );
            })
          )}
        </div>
      </section>

      <section aria-labelledby="inv-people-heading" className="inv-admin-section">
        <h2 className="inv-admin-h2" id="inv-people-heading">
          People
        </h2>
        <div className="inv-table-card sq">
          <div className="inv-table-head inv-people-cols">
            <span>User ID</span>
            <span>Google account</span>
            <span>Invite</span>
            <span>AI today</span>
            <span>Status</span>
            <span />
          </div>

          {!loading && people.length === 0 ? (
            <p className="inv-table-empty">No invited accounts yet.</p>
          ) : (
            people.map((person) => {
              const badge = PERSON_STATUS_BADGE[person.status];
              const isDeleted = person.status === "deleted_blocked";
              const isDisabled = person.status === "disabled";
              const isLimitReached = person.status === "limit_reached";
              const isFaint = isDeleted || isDisabled;

              return (
                <div
                  className={`inv-table-row inv-people-cols ${isFaint ? "inv-table-row--faint" : ""}`}
                  key={person.id}
                >
                  <span className="inv-cell-strong">
                    {isDeleted ? "Deleted account" : person.user_id || "—"}
                  </span>
                  <span style={{ color: isFaint ? "inherit" : "var(--muted)" }}>
                    <span className="inv-mobile-label">Google:</span>
                    {isDeleted ? "—" : person.email || "Not connected"}
                  </span>
                  <span style={{ color: isFaint ? "inherit" : "var(--muted)" }}>
                    <span className="inv-mobile-label">Invite:</span>
                    {person.invite_label || "—"}
                  </span>
                  <span
                    style={{
                      fontVariantNumeric: "tabular-nums",
                      color: isLimitReached ? "var(--warn)" : undefined,
                    }}
                  >
                    <span className="inv-mobile-label">AI today:</span>
                    {person.ai_today !== null ? `${person.ai_today} of ${dailyLimit}` : "—"}
                  </span>
                  <span>
                    <span className={`inv-badge inv-badge--${badge.tone}`}>{badge.label}</span>
                  </span>
                  <span className="inv-row-actions">
                    {isDeleted ? (
                      <button
                        className="gw-btn gw-btn-secondary sq inv-row-btn"
                        disabled={busyId === person.id}
                        onClick={() => void handleAllowNewAccount(person)}
                        type="button"
                      >
                        Allow a new account
                      </button>
                    ) : isDisabled ? (
                      <button
                        className="gw-btn gw-btn-secondary sq inv-row-btn"
                        disabled={busyId === person.id}
                        onClick={() => void handleEnable(person)}
                        type="button"
                      >
                        Enable
                      </button>
                    ) : (
                      <>
                        <button
                          className="gw-btn gw-btn-secondary sq inv-row-btn"
                          disabled={busyId === person.id}
                          onClick={() => void handleResetPassword(person)}
                          type="button"
                        >
                          Reset password
                        </button>
                        <button
                          className="gw-btn gw-btn-ghost sq inv-row-btn inv-row-btn-danger"
                          disabled={busyId === person.id}
                          onClick={() => {
                            setDisableError("");
                            setDisableTarget(person);
                          }}
                          type="button"
                        >
                          Disable
                        </button>
                      </>
                    )}
                  </span>
                </div>
              );
            })
          )}
        </div>
      </section>

      <NewInviteDialog
        googleAccountsUsed={googleAccountsUsed}
        onClose={() => setNewDialogOpen(false)}
        onCreated={(res, createdLabel) => {
          setNewDialogOpen(false);
          setLinksById(saveLinkForInvite(res.id, res.link));
          setReadyDialog({ label: createdLabel, result: res });
          void loadAll();
        }}
        open={newDialogOpen}
      />

      <InviteReadyDialog
        label={readyDialog?.label ?? ""}
        onClose={() => setReadyDialog(null)}
        open={Boolean(readyDialog)}
        result={readyDialog?.result ?? null}
      />

      <ResetLinkDialog
        link={resetDialog?.link ?? ""}
        onClose={() => setResetDialog(null)}
        open={Boolean(resetDialog)}
        userId={resetDialog?.userId ?? ""}
      />

      <DisablePersonDialog
        busy={Boolean(disableTarget && busyId === disableTarget.id)}
        error={disableError}
        onCancel={() => {
          setDisableError("");
          setDisableTarget(null);
        }}
        onConfirm={() => void handleConfirmDisable()}
        person={disableTarget}
      />
    </main>
  );
}
