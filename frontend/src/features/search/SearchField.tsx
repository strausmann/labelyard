// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { useLingui } from "@lingui/react/macro";
import type { RefObject } from "react";
import { CloseIcon, SearchIcon } from "../../shell/icons";
import type { Search } from "./useSearch";

/** The field with its magnifier and, while there is text, a button that empties it and hands the focus back. */
export function SearchField({ search, field }: { search: Search; field: RefObject<HTMLInputElement | null> }) {
  const { t } = useLingui();
  return (
    <>
      <SearchIcon width={18} height={18} className="pointer-events-none absolute top-1/2 left-3 -translate-y-1/2 text-ink-3" />
      <input
        {...search.inputProps}
        ref={field}
        className="h-11 w-full rounded-r2 border border-line-strong bg-sunken pr-11 pl-10 text-ink placeholder:text-ink-3 focus-visible:outline-3 focus-visible:outline-offset-2 focus-visible:outline-link [&::-webkit-search-cancel-button]:appearance-none"
      />
      {search.value !== "" && (
        <button
          type="button"
          aria-label={t`Clear the search`}
          // The field keeps the focus (and a phone its keyboard) through the press.
          onMouseDown={(event) => event.preventDefault()}
          onClick={() => {
            field.current?.focus();
            search.clear();
          }}
          onKeyDown={(event) => {
            if (event.key !== "Escape") return;
            // Escape may empty the field, which removes this button: the focus moves first.
            field.current?.focus();
            search.onKeyDown(event);
          }}
          className="press absolute top-0 right-0 flex size-11 cursor-pointer items-center justify-center rounded-r2 text-ink-2 hover:text-ink focus-visible:outline-3 focus-visible:outline-offset-1 focus-visible:outline-link"
        >
          <CloseIcon width={16} height={16} />
        </button>
      )}
    </>
  );
}
