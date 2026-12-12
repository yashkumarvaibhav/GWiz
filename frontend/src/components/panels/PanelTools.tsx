import { useViewportTier } from "../shell/useViewportTier";
import { Search, X, RotateCw, ExternalLink } from "lucide-react";
import type { ReactNode } from "react";
export function SearchBar({
  label,
  value,
  change,
  submit,
  refresh,
  children,
}: {
  label: string;
  value: string;
  change: (value: string) => void;
  refresh?: () => void;
  submit: (value: string) => void;
  children?: ReactNode;
}) {
  const phone = useViewportTier() === "phone";
  return (
    <div className="pb-tools">
      <form
        className="pb-search"
        onSubmit={(e) => {
          e.preventDefault();
          submit(value.trim());
        }}
      >
        <Search size={16} />
        <input
          aria-label={label}
          placeholder={phone && label.length > 15 ? "Search" : label}
          value={value}
          onChange={(e) => {
            change(e.target.value);
            if (!e.target.value) submit("");
          }}
        />
        {value && (
          <button
            type="button"
            aria-label="Clear search"
            onClick={() => {
              change("");
              submit("");
            }}
          >
            <X size={16} />
          </button>
        )}
      </form>
      {children}
      {refresh && (
        <button title="Refresh" aria-label="Refresh" onClick={refresh}>
          <RotateCw size={16} />
        </button>
      )}
    </div>
  );
}
export function LinkOut({ href, label, children }: { href?: string | null; label: string; children?: ReactNode }) {
  return href && /^https?:\/\//i.test(href) ? (
    <a aria-label={label} title={label} href={href} target="_blank" rel="noopener noreferrer">
      <ExternalLink size={16} />
      {children}
    </a>
  ) : null;
}
export function Avatar({ name, photo }: { name: string; photo?: string | null }) {
  return (
    <span aria-hidden="true" className="pb-avatar">
      {photo ? <img src={photo} alt="" referrerPolicy="no-referrer" /> : name.trim()[0]?.toUpperCase()}
    </span>
  );
}
