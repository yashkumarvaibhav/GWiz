import { featureRowsContent } from "./copy";

type FeatureRowsProps = {
  isPhone: boolean;
};

export function FeatureRows({ isPhone }: FeatureRowsProps) {
  if (isPhone) {
    const { actions } = featureRowsContent;
    return (
      <section aria-labelledby="lp-feature-actions-title" className="lp-feature-phone">
        <div className="lp-feature-phone-copy">
          <h2 className="lp-h2 lp-feature-h2" id="lp-feature-actions-title">
            {actions.title}
          </h2>
          <p className="lp-feature-phone-body">{actions.phoneBody}</p>
        </div>
        <div className="lp-feature-phone-stage">
          <div className="sq lp-feature-phone-frame">
            <img
              alt={actions.phoneShot.alt}
              className="lp-shot-img"
              height={actions.phoneShot.height}
              loading="lazy"
              src={actions.phoneShot.src}
              width={actions.phoneShot.width}
            />
          </div>
        </div>
      </section>
    );
  }

  const { actions, context } = featureRowsContent;

  return (
    <>
      <section aria-labelledby="lp-feature-actions-title" className="lp-feature">
        <div className="lp-feature-grid lp-feature-grid--right">
          <div className="lp-feature-copy">
            <h2 className="lp-h2 lp-feature-h2" id="lp-feature-actions-title">
              {actions.title}
            </h2>
            <p className="lp-feature-body">{actions.desktopBody}</p>
          </div>
          <div className="lp-feature-media lp-feature-media--right">
            <div className="sq lp-feature-frame lp-feature-frame--right">
              <img
                alt={actions.desktopShot.alt}
                className="lp-feature-img"
                height={actions.desktopShot.height}
                loading="lazy"
                src={actions.desktopShot.src}
                width={actions.desktopShot.width}
              />
            </div>
          </div>
        </div>
      </section>

      <section aria-labelledby="lp-feature-context-title" className="lp-feature lp-feature--second">
        <div className="lp-feature-grid lp-feature-grid--left">
          <div className="lp-feature-media lp-feature-media--left">
            <div className="sq lp-feature-frame lp-feature-frame--left">
              <img
                alt={context.shot.alt}
                className="lp-feature-img"
                height={context.shot.height}
                loading="lazy"
                src={context.shot.src}
                width={context.shot.width}
              />
            </div>
          </div>
          <div className="lp-feature-copy">
            <h2 className="lp-h2 lp-feature-h2" id="lp-feature-context-title">
              {context.title}
            </h2>
            <p className="lp-feature-body">{context.body}</p>
          </div>
        </div>
      </section>
    </>
  );
}
