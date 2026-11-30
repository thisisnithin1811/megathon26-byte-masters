"use client";

import dynamic from "next/dynamic";

// The form's month columns depend on today's date, so it renders in the browser only
// (a date read during prerendering would freeze the months into the static shell).
export const AssessFormLazy = dynamic(() => import("./assess-form").then((m) => m.AssessForm), {
  ssr: false,
  loading: () => <div className="skeleton" style={{ height: 520 }} />,
});
