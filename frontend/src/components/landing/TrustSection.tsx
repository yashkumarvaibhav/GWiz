import { BadgeCheck, LockKeyhole, ShieldCheck, UserCheck } from "lucide-react";
import { trustPoints } from "./copy";

const trustIcons = [ShieldCheck, LockKeyhole, BadgeCheck, UserCheck];

export function TrustSection() {
  return (
    <section className="lp-section lp-section-alt" aria-labelledby="lp-trust-title">
      <div className="lp-section-inner lp-trust-layout" data-reveal>
        <div className="lp-section-heading">
          <p className="lp-eyebrow">Trust</p>
          <h2 id="lp-trust-title">Every action stays reviewable</h2>
          <p>
            The strongest part of GWiz is not that it can act across Workspace. It is that important actions pause for you first.
          </p>
        </div>
        <div className="lp-trust-list">
          {trustPoints.map((point, index) => {
            const Icon = trustIcons[index];
            return (
              <div className="lp-trust-item" key={point}>
                <span>
                  <Icon size={18} aria-hidden="true" />
                </span>
                <p>{point}</p>
              </div>
            );
          })}
        </div>
      </div>
    </section>
  );
}
