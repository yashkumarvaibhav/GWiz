type WordmarkProps = {
  size?: "sidebar" | "mobile" | "drawer";
};

/** Lowercase "gwiz" wordmark with orange "wiz" and the 4-point spark above the dotless i. */
export function Wordmark({ size = "sidebar" }: WordmarkProps) {
  return (
    <span aria-label="GWiz" className={`gw-wordmark gw-wordmark--${size}`} title="GWiz">
      <span aria-hidden="true">
        g
        <span className="gw-wordmark-accent">
          w
          <span className="gw-wordmark-i">
            {"\u0131"}
            <svg aria-hidden="true" className="gw-wordmark-spark" viewBox="0 0 24 24">
              <path
                d="M12 0C12.8 6.5 17.5 11.2 24 12 17.5 12.8 12.8 17.5 12 24 11.2 17.5 6.5 12.8 0 12 6.5 11.2 11.2 6.5 12 0Z"
                fill="currentColor"
              />
            </svg>
          </span>
          z
        </span>
      </span>
    </span>
  );
}

/** Compact 40px orange squircle icon with a dark lowercase "g" for the collapsed rail. */
export function AppMark() {
  return (
    <div aria-label="GWiz" className="gw-app-mark sq" title="GWiz">
      <span aria-hidden="true" className="gw-app-mark-glyph">
        g
      </span>
    </div>
  );
}
