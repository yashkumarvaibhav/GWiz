import { Search, X, ExternalLink } from "lucide-react";
import type { ReactNode } from "react";
export function SearchBar({
  label,
  value,
  change,
  submit,
  children,
}: {
  label: string;
  value: string;
  change: (value: string) => void;
  submit: (value: string) => void;
  children?: ReactNode;
}) {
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
          placeholder={label}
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
