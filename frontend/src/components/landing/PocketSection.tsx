import { pocketContent } from "./copy";

export function PocketSection() {
  return (
    <section aria-labelledby="lp-pocket-title" className="lp-pocket" data-anim-section="">
      <div className="lp-pocket-grid">
        <div className="lp-pocket-copy">
          <h2 className="lp-h2 lp-pocket-title" id="lp-pocket-title">
            {pocketContent.title}
          </h2>
          <p className="lp-pocket-body">{pocketContent.body}</p>
        </div>
        <div className="lp-pocket-fan">
          {pocketContent.phones.map((phone) => (
            <div className={`lp-fan sq lp-pocket-phone lp-pocket-phone--${phone.slot}`} key={phone.slot}>
              <img
                alt={phone.alt}
                className="lp-shot-img"
                height={phone.height}
                loading="lazy"
                src={phone.src}
                width={phone.width}
              />
            </div>
          ))}
        </div>
      </div>
    </section>
  );
}
