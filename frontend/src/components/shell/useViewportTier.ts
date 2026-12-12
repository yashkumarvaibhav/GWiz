import { useEffect, useState } from "react";

import type { ViewportTier } from "./types";

function getViewportTier(): ViewportTier {
  if (typeof window === "undefined") {
    return "desktop";
  }
  const width = window.innerWidth;
  if (width >= 1280) {
    return "desktop";
  }
  if (width >= 1024) {
    return "laptop";
  }
  if (width >= 768) {
    return "tablet";
  }
  return "phone";
}

/** Tracks the four shell layout breakpoints defined in the revamp spec. */
export function useViewportTier(): ViewportTier {
  const [tier, setTier] = useState<ViewportTier>(() => getViewportTier());

  useEffect(() => {
    const update = () => setTier(getViewportTier());
    const queries = [
      window.matchMedia("(min-width: 1280px)"),
      window.matchMedia("(min-width: 1024px)"),
      window.matchMedia("(min-width: 768px)"),
    ];
    for (const mq of queries) {
      mq.addEventListener("change", update);
    }
    window.addEventListener("resize", update);
    update();
    return () => {
      for (const mq of queries) {
        mq.removeEventListener("change", update);
      }
      window.removeEventListener("resize", update);
    };
  }, []);

  return tier;
}
