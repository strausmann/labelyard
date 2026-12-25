// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { plural } from "@lingui/core/macro";
import { useLingui } from "@lingui/react/macro";
import type { AsnPreview } from "./api";
import { labelText, numberSegments, previewWords } from "./text";

/** Every number is mono and bold like the mockup's `seqtext`; only a gap number is green. */
const KIND_CLASS = { gap: "text-ok", tail: "text-ink", then: "text-ink" } as const;

/**
 * The numbers a job takes, written in the language of the page from the typed runs, the head and the padding, and the line
 * under them: how many labels, how many are gaps, where the list ends. Gap numbers are green (the legend of the numbers
 * page names them too), the words "then from" are quiet; nothing here is parsed from a sentence of the hub.
 */
export function NumbersLine({ preview, mode, freeCells, ago }: { preview: AsnPreview; mode: "new" | "use_up"; freeCells: number; ago: string }) {
  const { t } = useLingui();
  const segments = numberSegments(preview, previewWords());
  const gaps = preview.free.runs.reduce((sum, run) => sum + (run.last - run.first + 1), 0);
  const fresh = preview.count - gaps;
  const from = preview.free.open_from === null ? null : labelText(preview.head, preview.padding, preview.free.open_from);
  const to = preview.ends_at === null ? null : labelText(preview.head, preview.padding, preview.ends_at);
  const count = preview.count;

  const parts: string[] = [plural(count, { one: "# label", other: "# labels" })];
  if (mode === "use_up") parts.push(plural(freeCells, { one: "fills the # free cell", other: "fills the # free cells" }));
  if (gaps > 0 && fresh > 0 && from && to) {
    parts.push(plural(gaps, { one: `# gap filled, ${fresh} new, from ${from} to ${to}`, other: `# gaps filled, ${fresh} new, from ${from} to ${to}` }));
  } else if (gaps > 0 && to) {
    parts.push(plural(gaps, { one: `# gap filled, ends at ${to}`, other: `# gaps filled, ends at ${to}` }));
  } else if (from && to) {
    parts.push(count === 1 ? t`all new, ${from}` : t`all new, from ${from} to ${to}`);
  }

  return (
    <>
      <div role="group" aria-label={t`Numbers that will be printed`} className="m-0 font-mono text-[18px] leading-snug font-bold sm:text-[22px] [overflow-wrap:anywhere]">
        {segments.map((segment, i) => (
          <span key={i}>
            {segment.kind === "then" && segment.word !== undefined && segment.value !== undefined ? (
              // The quiet words and the number they lead to are one unit that never breaks apart; only the words are quiet.
              <span className="whitespace-nowrap">
                <span data-part="word" className="font-sans text-[15px] font-normal text-ink-2">
                  {segment.word}
                </span>{" "}
                <span data-part="open" className="font-bold text-ink">
                  {segment.value}
                </span>
              </span>
            ) : (
              <span data-part={segment.kind} className={`${KIND_CLASS[segment.kind]} ${segment.kind === "gap" ? "whitespace-nowrap" : ""}`}>
                {segment.text}
              </span>
            )}
            {i < segments.length - 1 ? ", " : ""}
          </span>
        ))}
      </div>
      {/* The age changes every minute: it stands outside the live region, or a screen reader would read the whole line again. */}
      <p className="m-0 text-small text-ink-2">
        <span role="status">{parts.join(" · ")}</span>
        {ago ? <span>{` · ${t`numbers checked live ${ago}`}`}</span> : null}
      </p>
    </>
  );
}
