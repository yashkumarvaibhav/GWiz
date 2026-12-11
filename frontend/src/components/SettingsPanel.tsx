import { FormEvent, useEffect, useMemo, useState } from "react";

import {
  deleteAccount,
  deleteMemory,
  fetchMemory,
  fetchPreferences,
  updatePreferences,
  upsertMemory,
} from "../api";
import type {
  MemoryEntry,
  ResponseStyle,
  UpdatePreferencesRequest,
  UserPreferences,
} from "../types";

type SettingsPanelProps = {
  open: boolean;
  onClose: () => void;
  onAccountDeleted: () => void;
};

type Tab = "preferences" | "memory" | "account";

const STYLE_OPTIONS: { value: ResponseStyle; label: string }[] = [
  { value: "concise", label: "Concise — short, direct answers" },
  { value: "balanced", label: "Balanced — default" },
  { value: "detailed", label: "Detailed — thorough explanations" },
];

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

export function SettingsPanel({ open, onClose, onAccountDeleted }: SettingsPanelProps) {
  const [tab, setTab] = useState<Tab>("preferences");

  if (!open) return null;

  return (
    <div className="settings-overlay" role="dialog" aria-modal="true" aria-label="Settings">
      <div className="settings-modal">
        <header className="settings-header">
          <h2>Settings</h2>
          <button aria-label="Close settings" className="settings-close" onClick={onClose} type="button">
            ×
          </button>
        </header>
        <nav className="settings-tabs" role="tablist">
          <button
            aria-selected={tab === "preferences"}
            className={`settings-tab ${tab === "preferences" ? "active" : ""}`}
            onClick={() => setTab("preferences")}
            role="tab"
            type="button"
          >
            Preferences
          </button>
          <button
            aria-selected={tab === "memory"}
            className={`settings-tab ${tab === "memory" ? "active" : ""}`}
            onClick={() => setTab("memory")}
            role="tab"
            type="button"
          >
            Memory
          </button>
          <button
            aria-selected={tab === "account"}
            className={`settings-tab ${tab === "account" ? "active" : ""}`}
            onClick={() => setTab("account")}
            role="tab"
            type="button"
          >
            Account
          </button>
        </nav>
        <div className="settings-body">
          {tab === "preferences" && <PreferencesTab />}
          {tab === "memory" && <MemoryTab />}
          {tab === "account" && <AccountTab onDeleted={onAccountDeleted} />}
        </div>
      </div>
    </div>
  );
}

function AccountTab({ onDeleted }: { onDeleted: () => void }) {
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
    } catch (err) {
      setError(err instanceof Error ? err.message : "Account deletion could not be completed.");
      setDeleting(false);
      return;
    }
    onDeleted();
  };

  return (
    <div className="settings-account">
      <nav aria-label="Privacy and support" className="settings-account-links">
        <a href="/privacy">Privacy Policy</a>
        <a href="/terms">Terms of Service</a>
        <a href="mailto:support@trygwiz.live">Contact</a>
      </nav>
      <section aria-labelledby="delete-account-title" className="settings-account-delete">
        <h3 id="delete-account-title">Delete my account and data</h3>
        <p>
          This permanently deletes your GWiz account, chats, uploads, and settings, and signs you out of all GWiz
          sessions. You will lose your saved history. Items you created or sent in Google Workspace stay there.
        </p>
        {confirming ? (
          <form className="settings-form" onSubmit={handleDelete}>
            <label className="settings-field">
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
            {error && <p className="settings-error" role="alert">{error}</p>}
            <div className="settings-actions settings-delete-actions">
              <button
                className="secondary-button"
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
              <button className="secondary-button danger-button" disabled={deleting || confirmation !== "DELETE"} type="submit">
                {deleting ? "Deleting…" : "Permanently delete account"}
              </button>
            </div>
          </form>
        ) : (
          <button className="secondary-button danger-button" onClick={() => setConfirming(true)} type="button">
            Delete my account and data
          </button>
        )}
      </section>
    </div>
  );
}

function PreferencesTab() {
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
      } catch (err) {
        if (!cancelled) setError(err instanceof Error ? err.message : "Failed to load preferences.");
      }
    })();
    return () => {
      cancelled = true;
    };
  }, []);

  if (error) return <p className="settings-error">{error}</p>;
  if (!prefs) return <p className="settings-loading">Loading preferences…</p>;

  const handleSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setError(null);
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
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to save preferences.");
    } finally {
      setSaving(false);
    }
  };

  return (
    <form className="settings-form" onSubmit={handleSubmit}>
      <label className="settings-field">
        <span>Default meeting duration</span>
        <select
          value={prefs.preferred_meeting_duration_minutes}
          onChange={(e) =>
            setPrefs({ ...prefs, preferred_meeting_duration_minutes: Number(e.target.value) })
          }
        >
          {DURATION_OPTIONS.map((mins) => (
            <option key={mins} value={mins}>
              {mins} minutes
            </option>
          ))}
        </select>
      </label>

      <div className="settings-row">
        <label className="settings-field">
          <span>Working hours start</span>
          <select
            value={prefs.preferred_hour_start}
            onChange={(e) =>
              setPrefs({ ...prefs, preferred_hour_start: Number(e.target.value) })
            }
          >
            {HOUR_OPTIONS.slice(0, 24).map((h) => (
              <option key={h} value={h}>
                {String(h).padStart(2, "0")}:00
              </option>
            ))}
          </select>
        </label>
        <label className="settings-field">
          <span>Working hours end</span>
          <select
            value={prefs.preferred_hour_end}
            onChange={(e) =>
              setPrefs({ ...prefs, preferred_hour_end: Number(e.target.value) })
            }
          >
            {HOUR_OPTIONS.slice(1).map((h) => (
              <option key={h} value={h}>
                {String(h).padStart(2, "0")}:00
              </option>
            ))}
          </select>
        </label>
      </div>

      <label className="settings-field">
        <span>Default timezone</span>
        <input
          list="settings-timezone-hints"
          maxLength={64}
          onChange={(e) => setPrefs({ ...prefs, default_timezone: e.target.value })}
          type="text"
          value={prefs.default_timezone}
        />
        <datalist id="settings-timezone-hints">
          {TIMEZONE_HINTS.map((tz) => (
            <option key={tz} value={tz} />
          ))}
        </datalist>
        <small>IANA name like Asia/Kolkata. Used as the default for new calendar events.</small>
      </label>

      <label className="settings-field">
        <span>Response style</span>
        <select
          value={prefs.response_style}
          onChange={(e) => setPrefs({ ...prefs, response_style: e.target.value as ResponseStyle })}
        >
          {STYLE_OPTIONS.map((opt) => (
            <option key={opt.value} value={opt.value}>
              {opt.label}
            </option>
          ))}
        </select>
      </label>

      <div className="settings-actions">
        <button className="primary-button" disabled={saving} type="submit">
          {saving ? "Saving…" : "Save preferences"}
        </button>
        {savedAt ? <span className="settings-saved">Saved at {savedAt}</span> : null}
      </div>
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
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load memory.");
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
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to save memory entry.");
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
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to update pin.");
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
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to delete entry.");
    } finally {
      setBusyKey(null);
    }
  };

  const capProgress = useMemo(() => Math.min(1, total / cap), [total, cap]);

  return (
    <div className="memory-tab">
      <p className="memory-blurb">
        Durable facts the assistant should remember about you across sessions. Pinned entries are
        always injected into the prompt; unpinned entries compete for budget oldest-first.
      </p>

      <div className="memory-cap-bar">
        <div className="memory-cap-fill" style={{ width: `${capProgress * 100}%` }} />
        <span className="memory-cap-label">
          {total} / {cap} entries
        </span>
      </div>

      {error ? <p className="settings-error">{error}</p> : null}

      <form className="memory-add-form" onSubmit={handleAdd}>
        <input
          aria-label="memory key"
          maxLength={256}
          onChange={(e) => setNewKey(e.target.value)}
          placeholder="key (e.g. fcs_full_name)"
          type="text"
          value={newKey}
        />
        <input
          aria-label="memory value"
          maxLength={4096}
          onChange={(e) => setNewValue(e.target.value)}
          placeholder="value (e.g. Foundations of Computer Security)"
          type="text"
          value={newValue}
        />
        <label className="memory-pin-toggle">
          <input
            checked={newPinned}
            onChange={(e) => setNewPinned(e.target.checked)}
            type="checkbox"
          />
          <span>pin</span>
        </label>
        <button
          className="primary-button compact-button"
          disabled={!newKey.trim() || !newValue.trim() || busyKey !== null}
          type="submit"
        >
          Add
        </button>
      </form>

      {loading ? (
        <p className="settings-loading">Loading memory…</p>
      ) : entries.length === 0 ? (
        <p className="memory-empty">No memory entries yet. Add some above or let the assistant remember things during chat.</p>
      ) : (
        <ul className="memory-list">
          {entries.map((entry) => (
            <li className={`memory-item ${entry.pinned ? "pinned" : ""}`} key={entry.key}>
              <div className="memory-item-head">
                <code className="memory-key">{entry.key}</code>
                <span className={`memory-source memory-source-${entry.source}`}>
                  {entry.source === "llm" ? "remembered by assistant" : "set by you"}
                </span>
              </div>
              <p className="memory-value">{entry.value}</p>
              <div className="memory-item-actions">
                <button
                  className="ghost-button compact-button"
                  disabled={busyKey === entry.key}
                  onClick={() => void handleTogglePin(entry)}
                  type="button"
                >
                  {entry.pinned ? "Unpin" : "Pin"}
                </button>
                <button
                  className="ghost-button compact-button danger"
                  disabled={busyKey === entry.key}
                  onClick={() => void handleDelete(entry)}
                  type="button"
                >
                  Forget
                </button>
                <span className="memory-ts">Updated {new Date(entry.updated_at).toLocaleString()}</span>
              </div>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
