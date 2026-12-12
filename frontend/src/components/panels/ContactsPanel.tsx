import { useState, useEffect, useRef } from "react";
import { Mail, Phone, Plus, Trash2, X } from "lucide-react";
import {
  genericPanelString as field,
  genericPanelStringList as values,
  type PanelModel,
} from "./useWorkspacePanels";
import { Avatar, LinkOut, SearchBar } from "./PanelTools";

function ContactCreateDialog({
  busy,
  error,
  onClose,
  onCreate,
}: {
  busy: boolean;
  error: string | null;
  onClose: () => void;
  onCreate: (payload: { name: string; email: string; phone: string; organization: string }) => void;
}) {
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [phone, setPhone] = useState("");
  const [organization, setOrganization] = useState("");

  const submit = () => {
    if (!name.trim() || busy) {
      return;
    }
    onCreate({
      name: name.trim(),
      email: email.trim(),
      phone: phone.trim(),
      organization: organization.trim(),
    });
  };

  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const dialog = ref.current!;
    dialog.showModal();
    return () => dialog.close();
  }, []);
  return (
    <dialog className="pb-dialog" ref={ref} aria-label="Create contact" onCancel={onClose}>
      <form
        onSubmit={(e) => {
          e.preventDefault();
          submit();
        }}
      >
        <div className="pb-dialog-head">
          <h3>Create contact</h3>
          <button aria-label="Close" className="icon-button" onClick={onClose} type="button">
            <X aria-hidden="true" size={16} />
          </button>
        </div>
        <label className="pb-field">
          <span>Name</span>
          <input
            autoFocus
            onChange={(event) => setName(event.target.value)}
            placeholder="First and last name"
            value={name}
          />
        </label>
        <label className="pb-field">
          <span>Email</span>
          <input
            onChange={(event) => setEmail(event.target.value)}
            placeholder="name@example.com"
            type="email"
            value={email}
          />
        </label>
        <label className="pb-field">
          <span>Phone</span>
          <input onChange={(event) => setPhone(event.target.value)} placeholder="Phone number" value={phone} />
        </label>
        <label className="pb-field">
          <span>Company</span>
          <input
            onChange={(event) => setOrganization(event.target.value)}
            placeholder="Company or organization"
            value={organization}
          />
        </label>
        {error && <p role="alert">{error}</p>}
        <div className="pb-dialog-actions">
          <button className="pb-composer-cancel" onClick={onClose} type="button">
            Cancel
          </button>
          <button className="pb-composer-save" disabled={busy || !name.trim()} type="submit">
            {busy ? "Saving…" : "Save"}
          </button>
        </div>
      </form>
    </dialog>
  );
}

export function ContactsPanel({ model: m }: { model: PanelModel }) {
  const { genericPanel: p } = m;
  const person = p.activeItem;
  const emails = person ? [...new Set([...values(person, "emails"), field(person, "email")].filter(Boolean))] : [];
  const phones = person ? [...new Set([...values(person, "phones"), field(person, "phone")].filter(Boolean))] : [];
  const email = emails[0];
  return (
    <div className="pb-scroll">
      <SearchBar
        refresh={m.refreshGenericPanel}
        label="Search contacts"
        value={m.peopleSearchDraft}
        change={m.setPeopleSearchDraft}
        submit={(q) => (q ? m.submitPeopleSearch() : m.clearPeopleSearch())}
      >
        <button className="pb-new" aria-label="Create contact" onClick={() => m.setPeopleCreateOpen(true)}>
          <Plus size={16} />
          New
        </button>
      </SearchBar>
      {person && (
        <article className="pb-card pb-contact">
          <div className="pb-line">
            <Avatar name={field(person, "name") || "?"} photo={field(person, "photo_url")} />
            <div className="pb-grow">
              <h2>{field(person, "name") || "Unnamed contact"}</h2>
              {[field(person, "job_title"), field(person, "organization")].filter(Boolean).join(" · ")}
            </div>
            <button aria-label="Close details" onClick={m.closeItem}>
              <X size={17} />
            </button>
          </div>
          <div className="pb-details">
            {emails.map((address) => (
              <a key={address} href={"mailto:" + address}>
                <Mail size={16} />
                {address}
              </a>
            ))}
            {phones.map((phone) => (
              <a key={phone} href={"tel:" + phone}>
                <Phone size={16} />
                {phone}
              </a>
            ))}
            {values(person, "addresses").map((address) => (
              <span key={address}>{address}</span>
            ))}
            {values(person, "urls").map((url) => (
              <LinkOut key={url} href={url} label={url}>
                {url}
              </LinkOut>
            ))}
            {field(person, "biography")}
          </div>
          <div className="pb-actions">
            {email && (
              <>
                <a href={"mailto:" + email}>Email</a>
                <a
                  href={
                    "https://calendar.google.com/calendar/render?action=TEMPLATE&add=" + encodeURIComponent(email)
                  }
                  target="_blank"
                  rel="noreferrer"
                >
                  Schedule a meeting
                </a>
              </>
            )}
            <LinkOut
              href={"https://contacts.google.com/person/" + encodeURIComponent(person.id)}
              label="Open in Contacts"
            />
            {p.activeCollectionId === "contacts" && (
              <button
                disabled={!!m.peopleBusy}
                aria-label={m.peopleDeleteArmed ? "Confirm delete" : "Delete"}
                title="Delete"
                onClick={() => m.runContactDelete(person)}
              >
                <Trash2 size={16} />
                {m.peopleDeleteArmed && "Confirm delete"}
              </button>
            )}
          </div>
        </article>
      )}
      <nav aria-label="Contact collections" className="pb-tabs">
        {p.collections.map((c) => (
          <button
            aria-pressed={c.id === p.activeCollectionId}
            key={c.id}
            onClick={() => m.changeGenericPanelCollection(c.id)}
          >
            {c.id === "contacts"
              ? "All" + (p.activeCollectionId === "contacts" && !p.query ? " " + p.rows.length : "")
              : c.label}
          </button>
        ))}
      </nav>
      <div className="pb-list">
        {p.loading ? (
          <p>Loading contacts…</p>
        ) : !p.rows.length ? (
          <p>No contacts found</p>
        ) : (
          p.rows
            .filter((row) => row.id !== person?.id)
            .map((row) => {
              const name = field(row, "name") || "Unnamed contact";
              return (
                <button
                  className="pb-main"
                  key={row.id}
                  onClick={(e) => {
                    m.openPersonItem(row);
                    e.currentTarget.closest(".pb-scroll")?.scrollTo(0, 0);
                  }}
                >
                  <Avatar name={name} photo={field(row, "photo_url")} />
                  <span>
                    {name}
                    <small>{field(row, "email") || field(row, "phone") || field(row, "organization")}</small>
                  </span>
                </button>
              );
            })
        )}
      </div>
      {m.peopleCreateOpen && (
        <ContactCreateDialog
          busy={!!m.peopleBusy}
          error={p.error}
          onClose={() => m.setPeopleCreateOpen(false)}
          onCreate={m.runContactCreate}
        />
      )}
    </div>
  );
}
