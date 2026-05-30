import { CalendarDays, FolderOpen, Mail, Users } from "lucide-react";
import { useRef, useState } from "react";
import type { KeyboardEvent } from "react";
import { featureTabs, type FeatureId } from "./copy";

const featureIcons = {
  gmail: Mail,
  calendar: CalendarDays,
  drive: FolderOpen,
  contacts: Users,
} satisfies Record<FeatureId, typeof Mail>;

export function FeatureTabs() {
  const [selectedFeature, setSelectedFeature] = useState<FeatureId>("gmail");
  const tabRefs = useRef<Array<HTMLButtonElement | null>>([]);

  const handleTabKeyDown = (event: KeyboardEvent<HTMLButtonElement>, index: number) => {
    if (event.key !== "ArrowRight" && event.key !== "ArrowLeft" && event.key !== "Home" && event.key !== "End") {
      return;
    }

    event.preventDefault();
    const lastIndex = featureTabs.length - 1;
    const nextIndex =
      event.key === "Home"
        ? 0
        : event.key === "End"
          ? lastIndex
          : event.key === "ArrowRight"
            ? index === lastIndex ? 0 : index + 1
            : index === 0 ? lastIndex : index - 1;
    const nextFeature = featureTabs[nextIndex];
    setSelectedFeature(nextFeature.id);
    tabRefs.current[nextIndex]?.focus();
  };

  return (
    <section className="lp-section" id="features" aria-labelledby="lp-features-title">
      <div className="lp-section-inner lp-feature-grid" data-reveal>
        <div className="lp-section-heading">
          <p className="lp-eyebrow">Features</p>
          <h2 id="lp-features-title">One assistant across your whole Workspace</h2>
          <p>
            Browse source context on one side, ask GWiz on the other, and keep every Workspace action reviewable.
          </p>
        </div>

        <div className="lp-tabs">
          <div className="lp-tablist" role="tablist" aria-label="Workspace features">
            {featureTabs.map((feature, index) => {
              const Icon = featureIcons[feature.id];
              const isSelected = selectedFeature === feature.id;
              return (
                <button
                  aria-controls={`lp-panel-${feature.id}`}
                  aria-selected={isSelected}
                  className={isSelected ? "active" : ""}
                  id={`lp-tab-${feature.id}`}
                  key={feature.id}
                  onClick={() => setSelectedFeature(feature.id)}
                  onKeyDown={(event) => handleTabKeyDown(event, index)}
                  ref={(node) => {
                    tabRefs.current[index] = node;
                  }}
                  role="tab"
                  tabIndex={isSelected ? 0 : -1}
                  type="button"
                >
                  <Icon size={17} aria-hidden="true" />
                  {feature.label}
                </button>
              );
            })}
          </div>

          {featureTabs.map((feature) => {
            const Icon = featureIcons[feature.id];
            return (
              <article
                aria-labelledby={`lp-tab-${feature.id}`}
                className="lp-tabpanel"
                hidden={selectedFeature !== feature.id}
                id={`lp-panel-${feature.id}`}
                key={feature.id}
                role="tabpanel"
              >
                <div className="lp-tab-copy">
                  <span>{feature.eyebrow}</span>
                  <h3>{feature.title}</h3>
                  <p>{feature.description}</p>
                  <ul>
                    {feature.bullets.map((bullet) => (
                      <li key={bullet}>{bullet}</li>
                    ))}
                  </ul>
                </div>
                <div className="lp-tab-preview" aria-hidden="true">
                  <Icon size={26} />
                  <strong>{feature.previewTitle}</strong>
                  <span>{feature.previewMeta}</span>
                </div>
              </article>
            );
          })}
        </div>
      </div>
    </section>
  );
}
