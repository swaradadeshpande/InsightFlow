import fs from "node:fs";
import * as vega from "vega";
import * as vl from "vega-lite";

let failures = 0;
for (const file of fs.readdirSync("/tmp/specs").sort()) {
  const spec = JSON.parse(fs.readFileSync(`/tmp/specs/${file}`, "utf8"));
  const messages = [];
  const logger = { level: () => logger, warn: (...a) => messages.push("WARN " + a.join(" ")), info() {}, debug() {}, error: (...a) => messages.push("ERROR " + a.join(" ")) };
  try {
    const compiled = vl.compile(spec, { logger }).spec;
    const view = new vega.View(vega.parse(compiled), { renderer: "none", logger });
    const svg = await view.toSVG();
    const marks = (svg.match(/<path|<rect|<circle/g) || []).length;
    const texts = [...svg.matchAll(/<text[^>]*>([^<]*)<\/text>/g)].map((m) => m[1]);
    const real = messages.filter((m) => !m.includes("event source: window")); const ok = svg.startsWith("<svg") && marks > 3 && real.length === 0;
    if (!ok) failures++;
    console.log(ok ? "OK  " : "FAIL", file.padEnd(24), "marks:", String(marks).padStart(3), messages.join(" | "));
    if (file === "odd_column_names.json") console.log("     axis titles/labels:", texts.filter((t) => /a\.b|x"y|p|q/.test(t)).slice(0, 6).join(" ; "));
    if (file === "bar_vertical.json") console.log("     sample labels:", texts.slice(0, 12).join(" ; "));
  } catch (e) {
    failures++;
    console.log("FAIL", file, e.message.slice(0, 200));
  }
}
process.exit(failures ? 1 : 0);
