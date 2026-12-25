// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { useMutation, useMutationState, useQuery, useQueryClient } from "@tanstack/react-query";
import { useCallback, useState } from "react";
import { ApiError, apiFetch } from "../../api/client";
import type { components } from "../../api/schema.gen";
import { INFO_KEY } from "../../app/session";
import { asnKey } from "../asn/api";
import { printersKey } from "../printers/api";
import { bumpWebAddressVersion } from "../inbox/useInboxCheck";
import { integrationStatusKey } from "./integrations/useIntegrationStatus";

export type SettingView = components["schemas"]["SettingView"];
export type AdminPrinter = components["schemas"]["app__api__routes__admin_printers_api__PrinterRead"];
export type PrinterCreate = components["schemas"]["PrinterCreatePayload"];
export type PrinterUpdate = components["schemas"]["PrinterUpdatePayload"];
export type IppProbeSummary = components["schemas"]["ProbeSummary"];
export type TrayIn = components["schemas"]["TrayIn"];
export type ApiKey = components["schemas"]["ApiKeyRead"];
export type ApiKeyCreated = components["schemas"]["ApiKeyCreateResponse"];
export type IntegrationTestResult = components["schemas"]["IntegrationTestResult"];
export type LogEntry = components["schemas"]["LogEntry"];
export type PrinterModel = components["schemas"]["PrinterModelRead"];

export const settingsKey = ["settings"] as const;
export const adminPrintersKey = ["admin", "printers"] as const;
export const apiKeysKey = ["admin", "api-keys"] as const;
export const printerModelsKey = ["admin", "printer-models"] as const;

export const useSettings = () =>
  useQuery({ queryKey: settingsKey, queryFn: () => apiFetch<SettingView[]>("/api/v1/settings") });

/** What a request that carried a secret ended with. The page that asked keeps it; the mutation cache does not. */
type Ended<TData> =
  | { isSuccess: true; isError: false; data: TData; error: null }
  | { isSuccess: false; isError: true; data: undefined; error: Error }
  | { isSuccess: false; isError: false; data: undefined; error: null };

const NOT_ENDED = { isSuccess: false, isError: false, data: undefined, error: null } as const;

interface SecretCallbacks<TData, TVariables> {
  onSuccess?: (data: TData, variables: TVariables) => void;
  onError?: (error: Error, variables: TVariables) => void;
  onSettled?: (data: TData | undefined, error: Error | null, variables: TVariables) => void;
}

export type SecretMutation<TData, TVariables> = {
  mutate: (variables: TVariables, callbacks?: SecretCallbacks<TData, TVariables>) => void;
  mutateAsync: (variables: TVariables) => Promise<TData>;
  /** Forgets the answer of the last request (the cache has forgotten the request itself already). */
  reset: () => void;
  isPending: boolean;
} & Ended<TData>;

/**
 * The one hook of every request of the settings that carries a secret (a token, an API key, a password): the save, the tests and
 * the writes of the Paperless connections. The request in the mutation cache holds its variables, so the typed secret would stay
 * there for the cache's life and show in devtools and error reporters. Here the request is dropped from the cache the moment it
 * has ended, whichever way it ended and whoever asked (`gcTime: 0` and a reset of the observer on settle), and the answer or the
 * refusal stays with the page in its own state. One place, so no call has to remember it.
 */
export function useSecretMutation<TData, TVariables>(options: {
  mutationFn: (variables: TVariables) => Promise<TData>;
  onSuccess?: (data: TData, variables: TVariables) => unknown;
  onSettled?: (data: TData | undefined, error: Error | null, variables: TVariables) => unknown;
}): SecretMutation<TData, TVariables> {
  const mutation = useMutation<TData, Error, TVariables>({ retry: false, ...options, gcTime: 0 });
  const [ended, setEnded] = useState<Ended<TData>>(NOT_ENDED);
  const { mutate: send, mutateAsync: sendAsync, reset: forget } = mutation;

  const mutate = useCallback(
    (variables: TVariables, callbacks: SecretCallbacks<TData, TVariables> = {}) => {
      setEnded(NOT_ENDED);
      send(variables, {
        onSuccess: (data, v) => {
          setEnded({ isSuccess: true, isError: false, data, error: null });
          callbacks.onSuccess?.(data, v);
        },
        onError: (error, v) => {
          setEnded({ isSuccess: false, isError: true, data: undefined, error });
          callbacks.onError?.(error, v);
        },
        onSettled: (data, error, v) => {
          callbacks.onSettled?.(data, error, v);
          forget();
        },
      });
    },
    [send, forget],
  );
  const mutateAsync = useCallback(
    async (variables: TVariables): Promise<TData> => {
      setEnded(NOT_ENDED);
      try {
        const data = await sendAsync(variables);
        setEnded({ isSuccess: true, isError: false, data, error: null });
        return data;
      } catch (error) {
        setEnded({ isSuccess: false, isError: true, data: undefined, error: error instanceof Error ? error : new Error(String(error)) });
        throw error;
      } finally {
        forget();
      }
    },
    [sendAsync, forget],
  );
  const reset = useCallback(() => {
    setEnded(NOT_ENDED);
    forget();
  }, [forget]);

  return { mutate, mutateAsync, reset, isPending: mutation.isPending, ...ended };
}

/** PUT only what changed. The answer is the fresh list; the sidebar's integration entries follow `/api/v1/info`. */
export function useSaveSettings() {
  const client = useQueryClient();
  return useSecretMutation({
    mutationFn: (values: Record<string, unknown>) =>
      apiFetch<SettingView[]>("/api/v1/settings", { method: "PUT", json: { values } }),
    onSuccess: (fresh, values) => {
      client.setQueryData(settingsKey, fresh);
      void client.invalidateQueries({ queryKey: INFO_KEY });
      // The hub forgot what it knew about the states when it saved: the overview and the page headers ask again.
      void client.invalidateQueries({ queryKey: integrationStatusKey });
      // The connection `default` of Paperless is these settings. The answer of this save cannot carry what the connection list
      // knows (the state, the visibility, the warning that another connection points to the same address), so the list is read again.
      if (Object.keys(values).some((key) => key.startsWith("integrations.paperless."))) void client.invalidateQueries({ queryKey: asnKey });
      // A public web address (#247) decides the "Open in" link and the code a print carries. What an open item, its
      // preview (cached for a minute) and the cart's verdicts hold was drawn under the old address, so it is asked again.
      for (const key of Object.keys(values)) {
        const app = /^integrations\.([a-z]+)\.web_url$/.exec(key)?.[1];
        if (!app) continue;
        void client.invalidateQueries({ queryKey: ["lookup", app] });
        void client.invalidateQueries({ queryKey: ["preview", app] });
        // The item lists carry a link per row, drawn under the old address (a list stays cached for 30 s).
        void client.invalidateQueries({ queryKey: ["lookup-list", app] });
        bumpWebAddressVersion(client);
        if (app === "grocy") void client.invalidateQueries({ queryKey: ["grocy-object"] });
      }
    },
    // The person switch (ADR 0080): after it is turned off no name and no checkout day may come from this browser's
    // cache, not even until a new answer arrives. The entries are dropped, not marked stale (a stale answer is still
    // shown while it is asked again), and a request still open is cancelled, so its answer cannot write the name back.
    // Items and details (`["lookup", app, ...]`), the item lists, the searches of the app and the search across the apps
    // (its groups hold this app's hits), and Grocy's own object pages hold names. The inbox and the previews never do:
    // the person-names guard sweeps them (`test_person_names_guard.py`). `onSettled`, not `onSuccess`: a save the hub
    // committed whose answer was lost leaves the same names in the cache, and a reset after a refused save is harmless.
    // Only this tab is reached; another open page keeps what it shows until it loads again.
    onSettled: (_fresh, _error, values) => {
      for (const key of Object.keys(values)) {
        const person = /^integrations\.([a-z]+)\.show_person_names$/.exec(key)?.[1];
        if (!person) continue;
        for (const queryKey of [["lookup", person], ["lookup-list", person], ["lookup-search", person], ["lookup-search-all"]]) {
          void client.resetQueries({ queryKey });
        }
        if (person === "grocy") void client.resetQueries({ queryKey: ["grocy-object"] });
      }
    },
  });
}

export const useTestIntegration = (name: string) =>
  useSecretMutation({
    mutationFn: (values: Record<string, unknown>) =>
      apiFetch<IntegrationTestResult>(`/api/v1/settings/integrations/${encodeURIComponent(name)}/test`, { method: "POST", json: { values } }),
  });

type Schemas = components["schemas"];
export type ConnectionDetail = Schemas["ConnectionDetail"];
export type ConnectionCreate = Schemas["ConnectionCreate"];
export type ConnectionPatch = Schemas["ConnectionPatch"];
export type ProbeIn = Schemas["ProbeIn"];
export type ProbeAnswer = Schemas["ProbeAnswer"];
export type SeriesIn = Schemas["SeriesIn"];
export type SeriesPatch = Schemas["SeriesPatch"];

const encode = encodeURIComponent;
export const connectionDetailKey = (id: string) => [...asnKey, "connection", id] as const;

/**
 * The admin's view of one connection, with its address (never its token). Read when an editor opens and not again while it is
 * open: what the person typed is a draft of this answer, and a second answer must not take it away.
 */
export const useConnectionDetail = (id: string | null) =>
  useQuery({
    queryKey: connectionDetailKey(id ?? ""),
    queryFn: () => apiFetch<ConnectionDetail>(`/api/v1/asn/connections/${encode(id ?? "")}`),
    enabled: id !== null,
    gcTime: 0,
    refetchOnWindowFocus: false,
    refetchOnReconnect: false,
  });

/** What a connection or series write changes: the list, the series, the numbers and the previews of every page read it again. */
const refreshAsn = (client: ReturnType<typeof useQueryClient>) => void client.invalidateQueries({ queryKey: asnKey });

export function useCreateConnection() {
  const client = useQueryClient();
  return useSecretMutation({
    mutationFn: (body: ConnectionCreate) => apiFetch<ConnectionDetail>("/api/v1/asn/connections", { method: "POST", json: body }),
    onSuccess: () => refreshAsn(client),
  });
}

export function usePatchConnection(id: string) {
  const client = useQueryClient();
  return useSecretMutation({
    mutationFn: (body: ConnectionPatch) => apiFetch<ConnectionDetail>(`/api/v1/asn/connections/${encode(id)}`, { method: "PATCH", json: body }),
    onSuccess: () => refreshAsn(client),
  });
}

export function useDeleteConnection() {
  const client = useQueryClient();
  return useMutation({
    retry: false,
    mutationFn: (id: string) => apiFetch<null>(`/api/v1/asn/connections/${encode(id)}`, { method: "DELETE" }),
    onSuccess: () => refreshAsn(client),
  });
}

/** Tests a connection: with no body the saved values, with one the typed values over them (a changed address needs its token). */
export const useProbeConnection = () =>
  useSecretMutation({
    mutationFn: ({ id, body }: { id: string; body?: ProbeIn }) =>
      apiFetch<ProbeAnswer>(`/api/v1/asn/connections/${encode(id)}/probe`, { method: "POST", ...(body ? { json: body } : {}) }),
  });

export function useCreateSeries(connection: string) {
  const client = useQueryClient();
  return useMutation({
    retry: false,
    mutationFn: (body: SeriesIn) => apiFetch<Schemas["SeriesRow"]>(`/api/v1/asn/connections/${encode(connection)}/series`, { method: "POST", json: body }),
    onSuccess: () => refreshAsn(client),
  });
}

export function useUpdateSeries(connection: string) {
  const client = useQueryClient();
  return useMutation({
    retry: false,
    mutationFn: ({ id, body }: { id: string; body: SeriesPatch }) =>
      apiFetch<Schemas["SeriesRow"]>(`/api/v1/asn/connections/${encode(connection)}/series/${encode(id)}`, { method: "PATCH", json: body }),
    onSuccess: () => refreshAsn(client),
  });
}

export function useDeleteSeries(connection: string) {
  const client = useQueryClient();
  return useMutation({
    retry: false,
    mutationFn: (id: string) => apiFetch<null>(`/api/v1/asn/connections/${encode(connection)}/series/${encode(id)}`, { method: "DELETE" }),
    onSuccess: () => refreshAsn(client),
  });
}

/** The printer models the hub has a driver for (#413): the model choice of the printer form. They change only with the hub. */
export const usePrinterModels = (enabled = true) =>
  useQuery({
    queryKey: printerModelsKey,
    queryFn: () => apiFetch<PrinterModel[]>("/api/v1/printer-models"),
    staleTime: Infinity,
    enabled,
  });

export const useAdminPrinters = () =>
  useQuery({
    queryKey: adminPrintersKey,
    queryFn: () => apiFetch<AdminPrinter[]>("/api/v1/admin/printers?include_disabled=true"),
  });

/** Keys of the printer writes, so a list row can ask which printers have a change in flight (see `usePrintersInFlight`). */
const PRINTER_UPDATE_KEY = ["admin-printers", "update"] as const;
const PRINTER_TOGGLE_KEY = ["admin-printers", "toggle"] as const;

/**
 * The slugs of the printers whose save, enable or disable has been sent and not answered. The hub answers
 * a disable only after the printer's current job is done, so this can last a while.
 */
export function usePrintersInFlight(): ReadonlySet<string> {
  const slugs = useMutationState({
    filters: { status: "pending", predicate: (m) => m.options.mutationKey?.[0] === "admin-printers" },
    select: (m) => (m.state.variables as { slug?: string } | undefined)?.slug,
  });
  return new Set(slugs.filter((slug): slug is string => typeof slug === "string"));
}

/** Create, update or switch a printer; the shell's printer lists refresh too. */
export function usePrinterAdmin() {
  const client = useQueryClient();
  const done = () => {
    void client.invalidateQueries({ queryKey: adminPrintersKey });
    void client.invalidateQueries({ queryKey: printersKey });
  };
  return {
    create: useMutation({
      mutationFn: (body: PrinterCreate) => apiFetch<AdminPrinter>("/api/v1/admin/printers", { method: "POST", json: body }),
      onSuccess: done,
    }),
    update: useMutation({
      mutationKey: PRINTER_UPDATE_KEY,
      mutationFn: ({ slug, body }: { slug: string; body: PrinterUpdate }) =>
        apiFetch<AdminPrinter>(`/api/v1/admin/printers/${encodeURIComponent(slug)}`, { method: "PUT", json: body }),
      onSuccess: done,
    }),
    toggle: useMutation({
      mutationKey: PRINTER_TOGGLE_KEY,
      mutationFn: ({ slug, enable }: { slug: string; enable: boolean }) =>
        apiFetch<AdminPrinter>(`/api/v1/admin/printers/${encodeURIComponent(slug)}/${enable ? "enable" : "disable"}`, { method: "POST" }),
      onSuccess: done,
    }),
  };
}

/** "Read printer": asks the printer at the address what it can do. Nothing is saved. */
export const useProbeIpp = () =>
  useMutation({
    mutationFn: (body: { uri: string; tls_verify: boolean }) =>
      apiFetch<IppProbeSummary>("/api/v1/admin/printers/ipp/probe", { method: "POST", json: body }),
  });

export const useApiKeys = () =>
  useQuery({ queryKey: apiKeysKey, queryFn: () => apiFetch<ApiKey[]>("/api/v1/admin/api-keys") });

export function useApiKeyAdmin() {
  const client = useQueryClient();
  const done = () => client.invalidateQueries({ queryKey: apiKeysKey });
  return {
    create: useMutation({
      mutationFn: (body: { name: string; scopes: string[]; allowed_printer_ids?: string[] }) =>
        apiFetch<ApiKeyCreated>("/api/v1/admin/api-keys", { method: "POST", json: body }),
      onSuccess: done,
    }),
    // Which printers a key may print on (#283); an empty list is every printer.
    setPrinters: useMutation({
      mutationFn: ({ id, allowed }: { id: string; allowed: string[] }) =>
        apiFetch<ApiKey>(`/api/v1/admin/api-keys/${encodeURIComponent(id)}`, { method: "PATCH", json: { allowed_printer_ids: allowed } }),
      onSuccess: done,
    }),
    revoke: useMutation({
      mutationFn: (id: string) => apiFetch<void>(`/api/v1/admin/api-keys/${encodeURIComponent(id)}`, { method: "DELETE" }),
      onSuccess: done,
    }),
  };
}

export const useLogs = () =>
  useQuery({ queryKey: ["system", "logs"], queryFn: () => apiFetch<LogEntry[]>("/api/v1/system/logs?limit=200") });

export interface Health {
  status: string;
  version: string;
  revision: string;
  build_date: string;
}
export interface Readiness {
  status: "ready" | "degraded" | "not-ready";
  checks: Record<string, { status: "ok" | "fail" | "skipped" | "stale"; detail?: string | null }>;
}

export const useHealth = () =>
  useQuery({ queryKey: ["system", "healthz"], queryFn: () => apiFetch<Health>("/healthz"), retry: false });

/** `/readiness` answers 503 with a full body when not ready; that body is the answer, not an error. */
export const useReadiness = () =>
  useQuery({
    queryKey: ["system", "readiness"],
    retry: false,
    queryFn: async (): Promise<Readiness> => {
      let response: Response;
      try {
        response = await fetch("/readiness", { credentials: "same-origin", headers: { Accept: "application/json" } });
      } catch {
        throw new ApiError(0, "network_error", "Network error");
      }
      if (response.status !== 200 && response.status !== 503) throw new ApiError(response.status, null, `HTTP ${response.status}`);
      return (await response.json()) as Readiness;
    },
  });
