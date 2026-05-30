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
    <section className="lp-section lp-section-alt" id="use-cases" aria-labelledby="lp-use-cases-title">
      <div className="lp-section-inner" data-reveal>
        <div className="lp-section-heading lp-section-heading-centered">
          <p className="lp-eyebrow">Use cases</p>
          <h2 id="lp-use-cases-title">Speed up everyday Workspace tasks</h2>
          <p>Give GWiz a small instruction and keep the relevant Workspace surface close while you review the result.</p>
        </div>
        <div className="lp-use-case-grid">
          {useCases.map((useCase) => {
            const Icon = useCaseIcons[useCase.icon];
            return (
              <article className="lp-use-card" key={useCase.title}>
                <span className="lp-card-icon">
                  <Icon size={20} aria-hidden="true" />
                </span>
                <h3>{useCase.title}</h3>
                <p>{useCase.description}</p>
              </article>
            );
          })}
        </div>
      </div>
    </section>
  );
}
