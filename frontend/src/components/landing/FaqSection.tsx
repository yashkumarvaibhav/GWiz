import { faqContent } from "./copy";

type FaqSectionProps = {
  isPhone: boolean;
};

export function FaqSection({ isPhone }: FaqSectionProps) {
  const items = isPhone ? faqContent.phoneItems : faqContent.desktopItems;

  return (
    <section aria-labelledby="lp-faq-title" className="lp-faq" id="faq">
      <h2 className="lp-h2 lp-faq-title" id="lp-faq-title">
        {faqContent.title}
      </h2>
      <div className="lp-faq-list">
        {items.map((item, index) => (
          <details className="sq lp-faq-item" key={item.question} open={index === 0}>
            <summary className="lp-faq-summary">{item.question}</summary>
            <p className="lp-faq-answer">{item.answer}</p>
          </details>
        ))}
      </div>
    </section>
  );
}
