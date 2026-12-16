// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

/** Test-only: renders one component inside the providers it needs (i18n, query cache, a router that knows the pages it links to). */

import { I18nProvider } from "@lingui/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { createMemoryHistory, createRootRoute, createRoute, createRouter, RouterProvider } from "@tanstack/react-router";
import { render } from "@testing-library/react";
import type { ReactNode } from "react";
import { i18n, initI18n } from "../../../../i18n";

export async function renderShared(ui: ReactNode, language: "en" | "de" = "en") {
  await initI18n(language);
  const root = createRootRoute({ component: () => <>{ui}</> });
  const page = (path: string) => createRoute({ getParentRoute: () => root, path, component: () => null });
  const router = createRouter({ routeTree: root.addChildren([page("/"), page("/settings/rules"), page("/settings/webhook-log"), page("/settings/rules/$integration/$rule")]), history: createMemoryHistory({ initialEntries: ["/"] }) });
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const utils = render(
    <QueryClientProvider client={client}>
      <I18nProvider i18n={i18n}>
        <RouterProvider router={router} />
      </I18nProvider>
    </QueryClientProvider>,
  );
  await router.load();
  return { ...utils, client };
}
