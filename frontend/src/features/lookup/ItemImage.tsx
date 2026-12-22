// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { useState, type ReactNode } from "react";
import type { LookupApp } from "./cart";

/** The long edge the image route produces; the box is square so the list never jumps when the picture arrives. */
const EDGE = { thumb: 160, detail: 640 } as const;

/** A named placeholder: an icon in a dashed box that says in words why there is no picture. */
export interface ItemImagePlaceholder {
  icon: ReactNode;
  /** The name when the integration said there is no picture. */
  none: string;
  /** The name when the picture was asked for and did not come. */
  failed: string;
}

export interface ItemImageProps {
  app: LookupApp;
  id: string;
  size: keyof typeof EDGE;
  alt: string;
  className?: string;
  /** The integration said the item has no picture (`LookupHit.image`): the placeholder shows at once and no request is made. */
  present?: boolean;
  /** The box's edge in CSS px when it differs from the picture's own long edge (a 72 px header box takes the 160 px picture). */
  edge?: number;
  placeholder?: ItemImagePlaceholder;
  /** Whether the item has a picture is not known yet: a neutral box, no label, no request. */
  pending?: boolean;
  /** Called once when a requested picture did not load, so the page can say so. */
  onFailed?: () => void;
}

/**
 * An item's picture from the hub's image route (the app's address and token never reach the browser).
 * The box has its size from the first paint; a 404 (no picture) or any failure leaves a quiet placeholder
 * in the same box.
 */
export function ItemImage({ app, id, size, alt, className = "", present = true, edge: boxEdge, placeholder, pending = false, onFailed }: ItemImageProps) {
  // The failure belongs to one picture: a changed item or size starts with a fresh try, without an effect.
  const source = `/api/v1/lookup/${app}/${encodeURIComponent(id)}/image?size=${size}`;
  const [failedSource, setFailedSource] = useState<string | null>(null);
  const failed = !present || failedSource === source;
  const edge = EDGE[size];
  // Square by aspect ratio, not by a fixed height: on a narrow screen the width gives way and the height follows.
  const box = { width: `min(${boxEdge ?? edge}px, 100%)` } as const;
  const base = `aspect-square shrink-0 overflow-hidden rounded-md bg-sunken ${className}`;
  if (pending) return <div data-testid="item-image-pending" aria-hidden="true" className={base} style={box} />;
  if (failed && placeholder) {
    return (
      <div
        role="img"
        aria-label={present ? placeholder.failed : placeholder.none}
        className={`${base} grid place-items-center border border-dashed border-line-strong text-ink-3`}
        style={box}
      >
        {placeholder.icon}
      </div>
    );
  }
  if (failed) return <div data-testid="item-image-placeholder" aria-hidden="true" className={base} style={box} />;
  return (
    <div className={base} style={box}>
      <img
        key={source}
        src={source}
        alt={alt}
        width={edge}
        height={edge}
        loading="lazy"
        decoding="async"
        onError={() => {
          setFailedSource(source);
          onFailed?.();
        }}
        className="size-full object-contain"
      />
    </div>
  );
}
