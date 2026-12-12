import { desktopSteps, phoneSteps, stepsHeading } from "./copy";

type StepsSectionProps = {
  isPhone: boolean;
};

export function StepsSection({ isPhone }: StepsSectionProps) {
  const steps = isPhone ? phoneSteps : desktopSteps;

  return (
    <section aria-labelledby="lp-how-title" className="lp-steps-section" id="how">
      <h2 className="lp-h2 lp-steps-heading" id="lp-how-title">
        {stepsHeading}
      </h2>
      <div className="lp-steps-grid">
        {steps.map((step) => (
          <article
            className={`lp-b lp-card sq lp-step-card${step.accent ? " lp-step-card--accent" : ""}`}
            key={step.number}
          >
            <span aria-hidden="true" className="lp-step-num">
              {step.number}
            </span>
            <div className="lp-step-copy">
              <h3 className="lp-step-title">{step.title}</h3>
              <p className="lp-step-body">{step.body}</p>
            </div>
          </article>
        ))}
      </div>
    </section>
  );
}
