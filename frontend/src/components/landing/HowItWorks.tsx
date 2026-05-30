import { CheckCircle2, Link2, ShieldCheck } from "lucide-react";
import { howSteps } from "./copy";

const stepIcons = [Link2, ShieldCheck, CheckCircle2];

export function HowItWorks() {
  return (
    <section className="lp-section" id="how" aria-labelledby="lp-how-title">
      <div className="lp-section-inner" data-reveal>
        <div className="lp-section-heading lp-section-heading-centered">
          <p className="lp-eyebrow">How it works</p>
          <h2 id="lp-how-title">Connect, review, act</h2>
          <p>A simple loop for Workspace work that needs automation without losing human control.</p>
        </div>
        <div className="lp-steps">
          {howSteps.map((step, index) => {
            const Icon = stepIcons[index];
            return (
              <article className="lp-step" key={step.title}>
                <span className="lp-step-index">0{index + 1}</span>
                <span className="lp-step-icon">
                  <Icon size={22} aria-hidden="true" />
                </span>
                <h3>{step.title}</h3>
                <p>{step.description}</p>
              </article>
            );
          })}
        </div>
      </div>
    </section>
  );
}
