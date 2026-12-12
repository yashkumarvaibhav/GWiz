import { privacyContent } from "./copy";

type PrivacyBandProps = {
  isPhone: boolean;
};

export function PrivacyBand({ isPhone }: PrivacyBandProps) {
  const cards = isPhone ? privacyContent.phoneCards : privacyContent.desktopCards;

  return (
    <section aria-labelledby="lp-privacy-title" className="lp-privacy" data-anim-section="" id="privacy">
      <div className="lp-privacy-inner">
        {isPhone ? (
          <>
            <div className="lp-fl2 sq lp-privacy-key">
              <img
                alt={privacyContent.keyImage.alt}
                aria-hidden="true"
                className="lp-privacy-key-img"
                height={privacyContent.keyImage.height}
                loading="lazy"
                src={privacyContent.keyImage.src}
                width={privacyContent.keyImage.width}
              />
            </div>
            <h2 className="lp-h2 lp-privacy-title" id="lp-privacy-title">
              {privacyContent.title}
            </h2>
          </>
        ) : (
          <div className="lp-privacy-head">
            <h2 className="lp-h2 lp-privacy-title" id="lp-privacy-title">
              {privacyContent.title}
            </h2>
            <div className="lp-fl2 sq lp-privacy-key">
              <img
                alt={privacyContent.keyImage.alt}
                aria-hidden="true"
                className="lp-privacy-key-img"
                height={privacyContent.keyImage.height}
                loading="lazy"
                src={privacyContent.keyImage.src}
                width={privacyContent.keyImage.width}
              />
            </div>
          </div>
        )}

        <div className="lp-privacy-cards">
          {cards.map((card) => (
            <article className="sq lp-privacy-card" key={card.title}>
              <h3 className="lp-privacy-card-title">{card.title}</h3>
              <p className="lp-privacy-card-body">{card.body}</p>
            </article>
          ))}
        </div>

        <a className="lp-b sq lp-privacy-cta" href="/privacy">
          {privacyContent.cta}
        </a>
      </div>
    </section>
  );
}
