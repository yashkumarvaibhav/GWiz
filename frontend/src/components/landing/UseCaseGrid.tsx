import { CalendarPlus, Clock3, FolderTree, GraduationCap, MailPlus, MessageSquareText } from "lucide-react";
import { useCases, type UseCaseIcon } from "./copy";

const useCaseIcons = {
  mail: MailPlus,
  calendar: CalendarPlus,
  folder: FolderTree,
  threads: MessageSquareText,
  meeting: Clock3,
  classroom: GraduationCap,
} satisfies Record<UseCaseIcon, typeof MailPlus>;

export function UseCaseGrid() {
  return (
    <section className="lp-section lp-usecase-section" id="use-cases" aria-labelledby="lp-use-cases-title">
      <div className="lp-section-inner">
        <div className="lp-section-heading lp-section-heading-centered">
          <h2 id="lp-use-cases-title" data-reveal>Speed up everyday tasks with GWiz</h2>
        </div>
        <div className="lp-use-case-grid">
          {useCases.map((useCase) => {
            const Icon = useCaseIcons[useCase.icon];
            return (
              <article className="lp-use-card" data-reveal key={useCase.title}>
                <span className="lp-card-icon">
                  <Icon size={32} aria-hidden="true" />
                </span>
                <h3>{useCase.title}</h3>
                <p>{useCase.description}</p>
                <a className="lp-card-link" href="#features" aria-label={`Learn more about ${useCase.title}`}>
                  Learn more
                </a>
              </article>
            );
          })}
        </div>
      </div>
    </section>
  );
}
