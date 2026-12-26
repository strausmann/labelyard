// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { useEffect, useState } from "react";

/**
 * A QR code drawn in the browser, never fetched from a service. The encoder is loaded only when a page that shows one opens,
 * from this origin (the wasm file is part of the build, like the scanner's). While it loads, or if it cannot, the code's box
 * stays empty and the text beside it says what the code holds.
 */
export function QrCode({ text, size, label }: { text: string; size: number; label: string }) {
  const [src, setSrc] = useState<string | null>(null);
  useEffect(() => {
    let live = true;
    void (async () => {
      try {
        const [{ prepareZXingModule, writeBarcode }, { default: wasmUrl }] = await Promise.all([
          import("zxing-wasm/writer"),
          import("zxing-wasm/writer/zxing_writer.wasm?url"),
        ]);
        prepareZXingModule({
          overrides: { locateFile: (path: string, prefix: string) => (path.endsWith(".wasm") ? wasmUrl : prefix + path) },
          fireImmediately: false,
        });
        const written = await writeBarcode(text, { format: "QRCode", ecLevel: "M" });
        if (live && written.svg) setSrc(`data:image/svg+xml;charset=utf-8,${encodeURIComponent(written.svg)}`);
      } catch {
        if (live) setSrc(null);
      }
    })();
    return () => {
      live = false;
    };
  }, [text]);
  return src ? (
    <img src={src} alt={label} width={size} height={size} className="block shrink-0 [image-rendering:pixelated]" />
  ) : (
    <span role="img" aria-label={label} style={{ width: size, height: size }} className="block shrink-0 border border-dashed border-line-strong" />
  );
}
