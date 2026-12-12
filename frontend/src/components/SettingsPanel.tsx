import { Check, LogOut, ExternalLink, Trash2, X } from "lucide-react";
import "./SettingsPanel.css";
import { FormEvent, useEffect, useMemo, useRef, useState } from "react";

import {
  deleteAccount,
  deleteMemory,
  fetchMemory,
  fetchPreferences,
  updatePreferences,
  upsertMemory,
} from "../api";
import type { MemoryEntry, UpdatePreferencesRequest, UserPreferences } from "../types";

import type { ThemePreference } from "../theme/theme";

type Appearance = { theme: ThemePreference; onTheme: (theme: ThemePreference) => void };
type Account = {
  name: string;
  email: string;
  userId?: string | null;
  inviteOnly?: boolean;
  onSignOut: () => Promise<void>;
  onReconnect: () => Promise<void>;
};
type SettingsPanelProps = Appearance &
  Account & {
    open: boolean;
    onClose: () => void;
    onAccountDeleted: () => void;
  };

type Tab = "preferences" | "memory" | "account";

const STYLE_OPTIONS = [
  { value: "concise", label: "Concise", hint: "Short and direct" },
  { value: "balanced", label: "Balanced", hint: "The default" },
  { value: "detailed", label: "Detailed", hint: "Full explanations" },
] as const;

function hourLabel(hour: number) {
  if (hour === 24) return "Midnight (24:00)";
  return `${hour % 12 || 12}:00 ${hour < 12 ? "am" : "pm"}`;
}

const HOUR_OPTIONS = Array.from({ length: 25 }, (_, i) => i);

const DURATION_OPTIONS = [15, 20, 25, 30, 45, 60, 75, 90, 120];

const TIMEZONE_HINTS = [
  "UTC",
  "Asia/Kolkata",
  "Asia/Singapore",
  "America/New_York",
  "America/Los_Angeles",
  "Europe/London",
  "Europe/Berlin",
];

export function SettingsPanel({
  open,
  onClose,
  onAccountDeleted,
  theme,
  onTheme,
  ...account
}: SettingsPanelProps) {
  const [tab, setTab] = useState<Tab>("preferences");

  const dialog = useRef<HTMLDialogElement>(null);

  useEffect(() => {
    const element = dialog.current;
    if (!open || !element) return;
    element.showModal();
    return () => element.close();
  }, [open]);

  if (!open) return null;

  return (
    <dialog ref={dialog} className="gw-settings" aria-label="Settings" onCancel={onClose}>
      <header>
        <h2>Settings</h2>
        <button aria-label="Close settings" onClick={onClose} type="button">
          <X size={20} strokeWidth={1.8} aria-hidden="true" />
        </button>
      </header>
      <nav role="tablist" aria-label="Settings">
        {(["preferences", "memory", "account"] as const).map((name) => (
          <button key={name} aria-selected={tab === name} onClick={() => setTab(name)} role="tab" type="button">
            {name[0].toUpperCase() + name.slice(1)}
          </button>
        ))}
      </nav>
      <div role="tabpanel" aria-label={tab} key={tab}>
        {tab === "preferences" && <PreferencesTab theme={theme} onTheme={onTheme} />}
        {tab === "memory" && <MemoryTab />}
        {tab === "account" && <AccountTab {...account} onDeleted={onAccountDeleted} />}
      </div>
    </dialog>
  );
}

function AccountTab({
  name,
  email,
  userId = null,
  inviteOnly = false,
  onSignOut,
  onReconnect,
  onDeleted,
}: Account & { onDeleted: () => void }) {
  const [signOutFailed, setSignOutFailed] = useState(false);
  const [connecting, setConnecting] = useState(false);
  const [failed, setFailed] = useState(false);
  const [confirming, setConfirming] = useState(false);
  const [confirmation, setConfirmation] = useState("");
  const [deleting, setDeleting] = useState(false);
  const [error, setError] = useState("");

  const handleDelete = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (deleting || confirmation !== "DELETE") return;
    setDeleting(true);
    setError("");
    try {
      await deleteAccount(confirmation);
    } catch {
      setError("Account deletion could not be completed.");
      setDeleting(false);
      return;
    }
    onDeleted();
  };

  const primaryName = inviteOnly && userId ? userId : name || email;
  const subtext = inviteOnly
    ? email
      ? `${email} · connected Google account`
      : "No Google account connected"
    : `${email} · signed in with Google`;

  return (
    <div className="pref-account">
      <div className="pref-profile">
        <span aria-hidden="true">{primaryName.slice(0, 1).toUpperCase()}</span>
        <div>
          <strong>{primaryName}</strong>
          <p>{subtext}</p>
        </div>
      </div>
      <nav aria-label="Privacy and support" className="pref-account-links">
        <div className="pref-access">
          <div>
            <strong>Google access</strong>
            <p>Gmail, Calendar, Drive and 7 more apps</p>
          </div>
          <button
            disabled={connecting}
            onClick={async () => {
              setFailed(false);
              setConnecting(true);
              try {
                await onReconnect();
              } catch {
                setFailed(true);
                setConnecting(false);
              }
            }}
          >
            Reconnect
          </button>
        </div>
        {failed && (
          <p role="alert" className="pref-error">
            Couldn’t reconnect to Google. Try again.
          </p>
        )}
        <a href="/privacy">
          Privacy policy <ExternalLink size={16} aria-hidden="true" />
        </a>
        <a href="/terms">
          Terms of service <ExternalLink size={16} aria-hidden="true" />
        </a>
        <a href="mailto:support@trygwiz.live">
          Contact support <small>support@trygwiz.live</small>
        </a>
      </nav>
      <section aria-labelledby="delete-account-title" className="pref-account-delete">
        <h3 id="delete-account-title">Delete my account and data</h3>
        <p>
          This permanently deletes your GWiz account, chats, uploads, and settings, and signs you out of all GWiz
          sessions. You will lose your saved history. Items you created or sent in Google Workspace stay there.
        </p>
        {confirming ? (
          <form className="pref-form" onSubmit={handleDelete}>
            <label className="pref-field">
              <span>Type DELETE to confirm</span>
              <input
                autoCapitalize="characters"
                autoComplete="off"
                autoFocus
                disabled={deleting}
                onChange={(event) => setConfirmation(event.target.value)}
                spellCheck={false}
                type="text"
                value={confirmation}
              />
            </label>
            {error && (
              <p className="pref-error" role="alert">
                {error}
              </p>
            )}
            <div className="pref-actions">
              <button
                disabled={deleting}
                onClick={() => {
                  setConfirming(false);
                  setConfirmation("");
                  setError("");
                }}
                type="button"
              >
                Cancel
              </button>
              <button className="danger" disabled={deleting || confirmation !== "DELETE"} type="submit">
                {deleting ? "Deleting…" : "Permanently delete account"}
              </button>
            </div>
          </form>
        ) : (
          <button className="danger" onClick={() => setConfirming(true)} type="button">
            Delete my account and data
          </button>
        )}
      </section>
      <button
        className="pref-logout"
        disabled={deleting}
        onClick={() => {
          setSignOutFailed(false);
          void onSignOut().catch(() => setSignOutFailed(true));
        }}
      >
        <LogOut size={17} /> Sign out
      </button>
      {signOutFailed && (
        <p role="alert" className="pref-error">
          Couldn’t sign out. Try again.
        </p>
      )}
    </div>
  );
}

function PreferencesTab({ theme, onTheme }: Appearance) {
  const [prefs, setPrefs] = useState<UserPreferences | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [savedAt, setSavedAt] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    void (async () => {
      try {
        const data = await fetchPreferences();
        if (!cancelled) setPrefs(data);
      } catch {
        if (!cancelled) setError("Failed to load preferences.");
      }
    })();
    return () => {
      cancelled = true;
    };
  }, []);

  if (error && !prefs) return <p className="pref-error">{error}</p>;
  if (!prefs) return <p className="pref-loading">Loading preferences…</p>;

  const handleSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setError(null);
    setSavedAt(null);
    setSaving(true);
    try {
      const payload: UpdatePreferencesRequest = {
        preferred_meeting_duration_minutes: prefs.preferred_meeting_duration_minutes,
        preferred_hour_start: prefs.preferred_hour_start,
        preferred_hour_end: prefs.preferred_hour_end,
        default_timezone: prefs.default_timezone,
        response_style: prefs.response_style,
      };
      const saved = await updatePreferences(payload);
      setPrefs(saved);
      setSavedAt(new Date().toLocaleTimeString());
    } catch {
      setError("Failed to save preferences.");
    } finally {
      setSaving(false);
    }
  };

  return (
    <form className="preferences" onSubmit={handleSubmit} onChange={() => setSavedAt(null)}>
      <div className="fields">
        <div role="group" aria-label="Appearance">
          <strong>Appearance</strong>
          <div className="pref-theme">
            {(["dark", "light", "system"] as const).map((mode) => (
              <button key={mode} type="button" aria-pressed={theme === mode} onClick={() => onTheme(mode)}>
                {mode === "system" ? (
                  <>
                    <span className="desktop-only">Match system</span>
                    <span className="phone-only">System</span>
                  </>
                ) : mode === "dark" ? (
                  "Dark"
                ) : (
                  "Light"
                )}
              </button>
            ))}
          </div>
        </div>
        <div role="group" aria-labelledby="response-style">
          <strong id="response-style">How GWiz writes to you</strong>
          <div className="styles">
            {STYLE_OPTIONS.map(({ value, label, hint }) => (
              <button
                key={value}
                type="button"
                aria-pressed={prefs.response_style === value}
                onClick={() => {
                  setPrefs({ ...prefs, response_style: value });
                  setSavedAt(null);
                }}
              >
                {label} <small>{hint}</small>
              </button>
            ))}
          </div>
        </div>
        <div className="schedule">
          <label className="pref-field">
            <span>
              <span className="desktop-only">Usual meeting length</span>
              <span className="phone-only">Meeting length</span>
            </span>
            <select
              value={prefs.preferred_meeting_duration_minutes}
              onChange={(e) => setPrefs({ ...prefs, preferred_meeting_duration_minutes: Number(e.target.value) })}
            >
              {DURATION_OPTIONS.map((mins) => (
                <option key={mins} value={mins}>
                  {mins} minutes
                </option>
              ))}
            </select>
          </label>
          <label className="pref-field">
            <span>Time zone</span>
            <input
              list="pref-timezone-hints"
              title="IANA time zone, e.g. Asia/Kolkata"
              maxLength={64}
              onChange={(e) => setPrefs({ ...prefs, default_timezone: e.target.value })}
              type="text"
              value={prefs.default_timezone}
            />
            <datalist id="pref-timezone-hints">
              {TIMEZONE_HINTS.map((tz) => (
                <option key={tz} value={tz} />
              ))}
            </datalist>
          </label>
          <label className="pref-field">
            <span>Workday starts</span>
            <select
              value={prefs.preferred_hour_start}
              onChange={(e) => setPrefs({ ...prefs, preferred_hour_start: Number(e.target.value) })}
            >
              {HOUR_OPTIONS.slice(0, 24).map((h) => (
                <option key={h} value={h}>
                  {hourLabel(h)}
                </option>
              ))}
            </select>
          </label>
          <label className="pref-field">
            <span>Workday ends</span>
            <select
              value={prefs.preferred_hour_end}
              onChange={(e) => setPrefs({ ...prefs, preferred_hour_end: Number(e.target.value) })}
            >
              {HOUR_OPTIONS.slice(1).map((h) => (
                <option key={h} value={h}>
                  {hourLabel(h)}
                </option>
              ))}
            </select>
          </label>
        </div>
        <p className="desktop-only">GWiz uses these when it suggests meeting times and drafts replies.</p>
      </div>
      <footer>
        {error && (
          <span role="alert" className="pref-error">
            {error}
          </span>
        )}
        {savedAt && (
          <span role="status" title={savedAt}>
            <Check size={16} aria-hidden="true" />
            Saved
          </span>
        )}
        <button disabled={saving} type="submit">
          {saving ? "Saving…" : "Save"}
        </button>
      </footer>
    </form>
  );
}

function MemoryTab() {
  const [entries, setEntries] = useState<MemoryEntry[]>([]);
  const [total, setTotal] = useState(0);
  const [cap, setCap] = useState(100);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [newKey, setNewKey] = useState("");
  const [newValue, setNewValue] = useState("");
  const [newPinned, setNewPinned] = useState(false);
  const [busyKey, setBusyKey] = useState<string | null>(null);

  const refresh = async () => {
    setError(null);
    setLoading(true);
    try {
      const data = await fetchMemory();
      setEntries(data.entries);
      setTotal(data.total);
      setCap(data.cap);
    } catch {
      setError("Failed to load memory.");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    void refresh();
  }, []);

  const handleAdd = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!newKey.trim() || !newValue.trim()) return;
    setBusyKey(newKey);
    setError(null);
    try {
      await upsertMemory(newKey.trim(), { value: newValue, pinned: newPinned });
      setNewKey("");
      setNewValue("");
      setNewPinned(false);
      await refresh();
    } catch {
      setError("Failed to save memory entry.");
    } finally {
      setBusyKey(null);
    }
  };

  const handleTogglePin = async (entry: MemoryEntry) => {
    setBusyKey(entry.key);
    setError(null);
    try {
      await upsertMemory(entry.key, { value: entry.value, pinned: !entry.pinned });
      await refresh();
    } catch {
      setError("Failed to update pin.");
    } finally {
      setBusyKey(null);
    }
  };

  const handleDelete = async (entry: MemoryEntry) => {
    if (!window.confirm(`Forget "${entry.key}"?`)) return;
    setBusyKey(entry.key);
    setError(null);
    try {
      await deleteMemory(entry.key);
      await refresh();
    } catch {
      setError("Failed to delete entry.");
    } finally {
      setBusyKey(null);
    }
  };

  const capProgress = useMemo(() => Math.min(1, total / cap), [total, cap]);

  return (
    <div className="fact-tab">
      <p className="fact-blurb">Facts GWiz keeps between chats. Pinned ones are used in every chat.</p>
      <div className="capacity">
        <span>
          <span style={{ width: `${capProgress * 100}%` }} />
        </span>
        {total} of {cap} used
      </div>

      {error ? <p className="pref-error">{error}</p> : null}

      <form className="fact-add-form" onSubmit={handleAdd}>
        <input
          aria-label="memory key"
          maxLength={256}
          onChange={(e) => setNewKey(e.target.value)}
          placeholder="Name, e.g. OS course"
          type="text"
          value={newKey}
        />
        <input
          aria-label="memory value"
          maxLength={4096}
          onChange={(e) => setNewValue(e.target.value)}
          placeholder="Operating Systems, CSE231"
          type="text"
          value={newValue}
        />
        <label className="fact-pin-toggle">
          <input checked={newPinned} onChange={(e) => setNewPinned(e.target.checked)} type="checkbox" />
          <span>Pin</span>
        </label>
        <button disabled={!newKey.trim() || !newValue.trim() || busyKey !== null} type="submit">
          Add
        </button>
      </form>

      {loading ? (
        <p className="pref-loading">Loading memory…</p>
      ) : entries.length === 0 ? (
        <p className="fact-empty">
          No memory entries yet. Add some above or let the assistant remember things during chat.
        </p>
      ) : (
        <ul className="fact-list">
          {entries.map((entry) => (
            <li key={entry.key}>
              <div
                title={`${entry.source === "llm" ? "Remembered by assistant" : "Set by you"} · Updated ${new Date(entry.updated_at).toLocaleString()}`}
              >
                <strong>{entry.key}</strong>
                <p>{entry.value}</p>
              </div>
              <button
                aria-label={`${entry.pinned ? "Unpin" : "Pin"} ${entry.key}`}
                aria-pressed={entry.pinned}
                disabled={busyKey === entry.key}
                onClick={() => void handleTogglePin(entry)}
                type="button"
              >
                {entry.pinned ? "Pinned" : "Pin"}
              </button>
              <button
                aria-label={`Forget ${entry.key}`}
                disabled={busyKey === entry.key}
                onClick={() => void handleDelete(entry)}
                type="button"
              >
                <Trash2 size={16} strokeWidth={1.8} aria-hidden="true" />
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
