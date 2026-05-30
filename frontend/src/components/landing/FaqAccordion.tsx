import { ChevronDown } from "lucide-react";
import { useState } from "react";
import { faqs } from "./copy";

export function FaqAccordion() {
  const [openIndex, setOpenIndex] = useState(0);

  return (
    <section className="lp-section" id="faq" aria-labelledby="lp-faq-title">
      <div className="lp-section-inner lp-faq-layout" data-reveal>
        <div className="lp-section-heading">
          <p className="lp-eyebrow">FAQ</p>
          <h2 id="lp-faq-title">Questions before you connect</h2>
          <p>Short answers about Workspace access, approvals, and what GWiz can do today.</p>
        </div>
        <div className="lp-faq-list">
          {faqs.map((item, index) => {
            const isOpen = openIndex === index;
            return (
              <article className={`lp-faq-item ${isOpen ? "open" : ""}`} key={item.question}>
                <h3>
                  <button
                    aria-controls={`lp-faq-answer-${index}`}
                    aria-expanded={isOpen}
                    onClick={() => setOpenIndex(isOpen ? -1 : index)}
                    type="button"
                  >
                    {item.question}
                    <ChevronDown size={18} aria-hidden="true" />
                  </button>
                </h3>
                <div hidden={!isOpen} id={`lp-faq-answer-${index}`}>
                  <p>{item.answer}</p>
                </div>
              </article>
            );
          })}
        </div>
      </div>
    </section>
  );
}
