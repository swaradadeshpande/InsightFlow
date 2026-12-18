import { useEffect, useRef, useState } from "react";

// Colours and fonts for every chart, kept here so charts match the rest of the app.
const THEME = {
  background: "transparent",
  font: "Source Sans 3, system-ui, sans-serif",
  title: { font: "Bricolage Grotesque, system-ui, sans-serif", fontSize: 16, fontWeight: 700, color: "#17212B", anchor: "start" },
  axis: {
    labelColor: "#5A6978", titleColor: "#17212B", labelFontSize: 12, titleFontSize: 12,
    gridColor: "#E3E8ED", domainColor: "#D6DDE4", tickColor: "#D6DDE4",
  },
  legend: { labelColor: "#5A6978", titleColor: "#17212B" },
  view: { stroke: null },
  range: { category: ["#0E6F68", "#C2662D", "#3F5BA9", "#B8860B", "#7A4E9A", "#2E8B57", "#A23B5A", "#5F6B76"] },
  bar: { fill: "#0E6F68" },
  line: { stroke: "#0E6F68", strokeWidth: 2.5 },
  point: { fill: "#0E6F68", stroke: "#0E6F68" },
};

// `chart` is { type, spec, note } from the API. The spec is built by our own backend from the
// real query result, and contains inline data only.
export default function Chart({ chart }) {
  const holder = useRef(null);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    let view = null;
    let cancelled = false;
    setFailed(false);

    // The chart library is big, so it is only downloaded the first time a chart appears.
    import("vega-embed")
      .then(({ default: embed }) =>
        embed(holder.current, structuredClone(chart.spec), { actions: false, renderer: "svg", config: THEME })
      )
      .then((result) => {
        if (cancelled) result.view.finalize();
        else view = result.view;
      })
      .catch(() => !cancelled && setFailed(true));

    return () => {
      cancelled = true;
      if (view) view.finalize();
    };
  }, [chart]);

  const label = chart.spec?.title?.text || "Chart";
  return (
    <figure className="rounded-lg border border-line p-3">
      {failed ? (
        <p className="text-sm text-warn">The chart couldn't be drawn. The result table below has the same numbers.</p>
      ) : (
        <div ref={holder} role="img" aria-label={`${label}. The result table below has the same numbers.`} className="w-full" />
      )}
      {chart.note && <figcaption className="mt-2 text-sm text-muted">{chart.note}</figcaption>}
    </figure>
  );
}
