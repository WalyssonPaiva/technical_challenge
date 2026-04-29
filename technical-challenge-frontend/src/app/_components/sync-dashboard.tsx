"use client";

import { useEffect, useState } from "react";

type EntityKey = "companies" | "addresses" | "contacts" | "deals";
type PanelSource = "local" | "remote";
type Primitive = string | number | boolean | null;
type EntityRecord = Record<string, Primitive | Primitive[]>;

type FieldType = "text" | "email" | "date" | "number" | "select";

type FieldConfig = {
  key: string;
  label: string;
  type: FieldType;
  requiredOnCreate: boolean;
  includeOnEdit: boolean;
  options?: string[];
  placeholder?: string;
};

type EntityConfig = {
  key: EntityKey;
  label: string;
  endpoint: string;
  fields: FieldConfig[];
  summary: string[];
};

type LocalListResponse = {
  items: EntityRecord[];
  page: number;
  limit: number;
  total: number;
  pages: number;
  has_next: boolean;
  has_previous: boolean;
};

type RemoteListResponse = {
  data: EntityRecord[];
  next_cursor: string | null;
  has_more: boolean;
};

type SyncResponse = {
  status: string;
  processed: number;
  succeeded: number;
  failed: number;
  needs_review: number;
};

const ENTITY_CONFIGS: EntityConfig[] = [
  {
    key: "companies",
    label: "Company",
    endpoint: "companies",
    summary: ["name", "domain", "industry", "size"],
    fields: [
      { key: "name", label: "Name", type: "text", requiredOnCreate: true, includeOnEdit: true },
      { key: "domain", label: "Domain", type: "text", requiredOnCreate: false, includeOnEdit: true },
      { key: "industry", label: "Industry", type: "text", requiredOnCreate: false, includeOnEdit: true },
      { key: "size", label: "Size", type: "text", requiredOnCreate: false, includeOnEdit: true, placeholder: "201-500" },
    ],
  },
  {
    key: "addresses",
    label: "Address",
    endpoint: "addresses",
    summary: ["company_id", "line1", "city", "country"],
    fields: [
      { key: "company_id", label: "Company ID", type: "text", requiredOnCreate: true, includeOnEdit: false },
      { key: "line1", label: "Line 1", type: "text", requiredOnCreate: true, includeOnEdit: true },
      { key: "line2", label: "Line 2", type: "text", requiredOnCreate: false, includeOnEdit: true },
      { key: "city", label: "City", type: "text", requiredOnCreate: true, includeOnEdit: true },
      { key: "state", label: "State", type: "text", requiredOnCreate: false, includeOnEdit: true },
      { key: "postal_code", label: "Postal Code", type: "text", requiredOnCreate: false, includeOnEdit: true },
      { key: "country", label: "Country", type: "text", requiredOnCreate: true, includeOnEdit: true, placeholder: "US" },
    ],
  },
  {
    key: "contacts",
    label: "Contact",
    endpoint: "contacts",
    summary: ["first_name", "last_name", "email", "title"],
    fields: [
      { key: "company_id", label: "Company ID", type: "text", requiredOnCreate: true, includeOnEdit: true },
      { key: "first_name", label: "First Name", type: "text", requiredOnCreate: true, includeOnEdit: true },
      { key: "last_name", label: "Last Name", type: "text", requiredOnCreate: true, includeOnEdit: true },
      { key: "email", label: "Email", type: "email", requiredOnCreate: false, includeOnEdit: true },
      { key: "phone", label: "Phone", type: "text", requiredOnCreate: false, includeOnEdit: true },
      { key: "title", label: "Title", type: "text", requiredOnCreate: false, includeOnEdit: true },
    ],
  },
  {
    key: "deals",
    label: "Deal",
    endpoint: "deals",
    summary: ["name", "stage", "amount", "currency"],
    fields: [
      { key: "name", label: "Name", type: "text", requiredOnCreate: true, includeOnEdit: true },
      {
        key: "stage",
        label: "Stage",
        type: "select",
        requiredOnCreate: true,
        includeOnEdit: true,
        options: ["prospect", "qualified", "proposal", "negotiation", "won", "lost"],
      },
      { key: "amount", label: "Amount", type: "number", requiredOnCreate: false, includeOnEdit: true },
      { key: "currency", label: "Currency", type: "text", requiredOnCreate: false, includeOnEdit: true, placeholder: "USD" },
      { key: "close_date", label: "Close Date", type: "date", requiredOnCreate: false, includeOnEdit: true },
    ],
  },
];

const DEFAULT_ENTITY: EntityKey = "companies";
const DEFAULT_LIMIT = 5;

function getEntityConfig(entity: EntityKey) {
  return ENTITY_CONFIGS.find((config) => config.key === entity)!;
}

function emptyFormData(entity: EntityKey) {
  const config = getEntityConfig(entity);
  return Object.fromEntries(config.fields.map((field) => [field.key, ""])) as Record<string, string>;
}

function seedFormData(entity: EntityKey, record: EntityRecord) {
  const config = getEntityConfig(entity);
  return Object.fromEntries(
    config.fields.map((field) => {
      const value = record[field.key];
      return [field.key, value == null ? "" : String(value)];
    }),
  ) as Record<string, string>;
}

function buildPayload(
  entity: EntityKey,
  formData: Record<string, string>,
  isEditing: boolean,
) {
  const config = getEntityConfig(entity);
  const payload: Record<string, string | null> = {};

  for (const field of config.fields) {
    if (isEditing && !field.includeOnEdit) {
      continue;
    }

    const rawValue = formData[field.key]?.trim() ?? "";
    if (!rawValue) {
      if (!isEditing && field.requiredOnCreate) {
        throw new Error(`${field.label} is required.`);
      }
      if (isEditing) {
        payload[field.key] = null;
      } else if (!field.requiredOnCreate) {
        payload[field.key] = null;
      }
      continue;
    }

    payload[field.key] = rawValue;
  }

  if (isEditing) {
    for (const key of Object.keys(payload)) {
      if (payload[key] === null && !config.fields.find((field) => field.key === key)?.includeOnEdit) {
        delete payload[key];
      }
    }
  }

  return payload;
}

function buildRequestPath(entity: EntityKey, recordId?: string) {
  const endpoint = getEntityConfig(entity).endpoint;
  return recordId ? `${endpoint}/${recordId}` : endpoint;
}

function formatValue(value: Primitive | Primitive[] | undefined) {
  if (value == null || value === "") {
    return "—";
  }

  if (Array.isArray(value)) {
    return value.length ? value.join(", ") : "—";
  }

  return String(value);
}

function titleFromSource(source: PanelSource) {
  return source === "local" ? "Local DB" : "Mock API";
}

function panelRoutePrefix(source: PanelSource) {
  return source === "local" ? "/api/local" : "/api/remote";
}

function SyncDashboard() {
  const [refreshKey, setRefreshKey] = useState(0);
  const [syncState, setSyncState] = useState<{
    pending: boolean;
    message: string | null;
    result: SyncResponse | null;
  }>({
    pending: false,
    message: null,
    result: null,
  });

  async function handleSync() {
    setSyncState({ pending: true, message: null, result: null });

    try {
      const response = await fetch("/api/local/sync", {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
        },
        body: JSON.stringify({
          dry_run: false,
          no_llm: false,
        }),
      });

      const body = await response.json();
      if (!response.ok) {
        throw new Error(body?.message ?? body?.detail ?? "Sync failed.");
      }

      setSyncState({
        pending: false,
        message: "Sync finished.",
        result: body,
      });
      setRefreshKey((current) => current + 1);
    } catch (error) {
      setSyncState({
        pending: false,
        message: error instanceof Error ? error.message : "Sync failed.",
        result: null,
      });
    }
  }

  return (
    <main className="min-h-screen bg-[linear-gradient(180deg,#f8fafc_0%,#eef2ff_100%)] text-slate-950">
      <div className="mx-auto flex min-h-screen max-w-7xl flex-col gap-6 px-4 py-6 sm:px-6 lg:px-8">
        <header className="rounded-3xl border border-slate-200 bg-white/85 p-5 shadow-[0_20px_70px_-40px_rgba(15,23,42,0.35)] backdrop-blur">
          <div className="flex flex-col gap-4 lg:flex-row lg:items-center lg:justify-between">
            <div className="space-y-1">
              <p className="text-xs font-semibold uppercase tracking-[0.25em] text-sky-700">
                Sync Console
              </p>
              <h1 className="text-3xl font-semibold tracking-tight text-slate-900">
                Local CRM vs Mock API
              </h1>
              <p className="max-w-2xl text-sm text-slate-600">
                Manage local records and mock records side by side, then run a full sync when you want both sides reconciled.
              </p>
            </div>
            <div className="flex flex-col items-start gap-3 lg:items-end">
              <button
                type="button"
                onClick={handleSync}
                disabled={syncState.pending}
                className="rounded-full bg-slate-950 px-5 py-2.5 text-sm font-semibold text-white transition hover:bg-slate-800 disabled:cursor-not-allowed disabled:bg-slate-400"
              >
                {syncState.pending ? "Syncing..." : "Sync now"}
              </button>
              <div className="text-sm text-slate-600">
                {syncState.message && <p>{syncState.message}</p>}
                {syncState.result && (
                  <p>
                    Status: <span className="font-medium text-slate-900">{syncState.result.status}</span> · Processed:{" "}
                    {syncState.result.processed} · Succeeded: {syncState.result.succeeded} · Failed:{" "}
                    {syncState.result.failed} · Review: {syncState.result.needs_review}
                  </p>
                )}
              </div>
            </div>
          </div>
        </header>

        <section className="grid gap-6 xl:grid-cols-2">
          <DataPanel source="local" refreshKey={refreshKey} />
          <DataPanel source="remote" refreshKey={refreshKey} />
        </section>
      </div>
    </main>
  );
}

function DataPanel({
  source,
  refreshKey,
}: {
  source: PanelSource;
  refreshKey: number;
}) {
  const [reloadTick, setReloadTick] = useState(0);
  const [entity, setEntity] = useState<EntityKey>(DEFAULT_ENTITY);
  const [items, setItems] = useState<EntityRecord[]>([]);
  const [loading, setLoading] = useState(true);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [feedback, setFeedback] = useState<string | null>(null);
  const [formData, setFormData] = useState<Record<string, string>>(emptyFormData(DEFAULT_ENTITY));
  const [editingId, setEditingId] = useState<string | null>(null);
  const [includeDeleted, setIncludeDeleted] = useState(false);
  const [page, setPage] = useState(1);
  const [limit, setLimit] = useState(DEFAULT_LIMIT);
  const [pages, setPages] = useState(0);
  const [total, setTotal] = useState(0);
  const [hasNext, setHasNext] = useState(false);
  const [hasPrevious, setHasPrevious] = useState(false);
  const [cursor, setCursor] = useState<string | null>(null);
  const [nextCursor, setNextCursor] = useState<string | null>(null);
  const [cursorHistory, setCursorHistory] = useState<string[]>([]);

  function handleEntityChange(nextEntity: EntityKey) {
    setEntity(nextEntity);
    setFormData(emptyFormData(nextEntity));
    setEditingId(null);
    setFeedback(null);
    setError(null);
    setPage(1);
    setPages(0);
    setTotal(0);
    setCursor(null);
    setNextCursor(null);
    setCursorHistory([]);
  }

  useEffect(() => {
    let cancelled = false;

    async function loadItems() {
      setLoading(true);
      setError(null);

      try {
        const params = new URLSearchParams();
        params.set("limit", String(limit));
        if (includeDeleted) {
          params.set("include_deleted", "true");
        }

        if (source === "local") {
          params.set("page", String(page));
        } else if (cursor) {
          params.set("cursor", cursor);
        }

        const response = await fetch(
          `${panelRoutePrefix(source)}/${buildRequestPath(entity)}?${params.toString()}`,
          { cache: "no-store" },
        );
        const body = await response.json();

        if (!response.ok) {
          throw new Error(body?.message ?? body?.detail ?? "Failed to load records.");
        }

        if (cancelled) {
          return;
        }

        if (source === "local") {
          const payload = body as LocalListResponse;
          setItems(payload.items);
          setPage(payload.page);
          setPages(payload.pages);
          setTotal(payload.total);
          setHasNext(payload.has_next);
          setHasPrevious(payload.has_previous);
        } else {
          const payload = body as RemoteListResponse;
          setItems(payload.data);
          setNextCursor(payload.next_cursor);
          setHasNext(payload.has_more);
          setHasPrevious(cursorHistory.length > 0);
          setPages(0);
          setTotal(0);
        }
      } catch (loadError) {
        if (!cancelled) {
          setItems([]);
          setError(loadError instanceof Error ? loadError.message : "Failed to load records.");
          setHasNext(false);
          setHasPrevious(source === "remote" ? cursorHistory.length > 0 : false);
        }
      } finally {
        if (!cancelled) {
          setLoading(false);
        }
      }
    }

    void loadItems();

    return () => {
      cancelled = true;
    };
  }, [cursor, cursorHistory.length, entity, includeDeleted, limit, page, refreshKey, reloadTick, source]);

  function resetForm() {
    setFormData(emptyFormData(entity));
    setEditingId(null);
  }

  async function handleSubmit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setSubmitting(true);
    setError(null);
    setFeedback(null);

    try {
      const isEditing = editingId !== null;
      const payload = buildPayload(entity, formData, isEditing);
      const response = await fetch(
        `${panelRoutePrefix(source)}/${buildRequestPath(entity, editingId ?? undefined)}`,
        {
          method: isEditing ? "PATCH" : "POST",
          headers: {
            "Content-Type": "application/json",
          },
          body: JSON.stringify(payload),
        },
      );

      const bodyText = await response.text();
      const body = bodyText ? (JSON.parse(bodyText) as Record<string, unknown>) : null;
      if (!response.ok) {
        throw new Error(
          (body?.message as string | undefined) ??
            (body?.detail as string | undefined) ??
            "Save failed.",
        );
      }

      setFeedback(isEditing ? "Record updated." : "Record created.");
      resetForm();

      if (source === "local") {
        setPage(1);
      } else {
        setCursor(null);
        setCursorHistory([]);
      }
      setReloadTick((current) => current + 1);
    } catch (submitError) {
      setError(submitError instanceof Error ? submitError.message : "Save failed.");
    } finally {
      setSubmitting(false);
    }
  }

  async function handleDelete(recordId: string) {
    setSubmitting(true);
    setError(null);
    setFeedback(null);

    try {
      const response = await fetch(`${panelRoutePrefix(source)}/${buildRequestPath(entity, recordId)}`, {
        method: "DELETE",
      });

      if (!response.ok) {
        const text = await response.text();
        const body = text ? (JSON.parse(text) as Record<string, unknown>) : null;
        throw new Error(
          (body?.message as string | undefined) ??
            (body?.detail as string | undefined) ??
            "Delete failed.",
        );
      }

      setFeedback("Record deleted.");
      if (editingId === recordId) {
        resetForm();
      }

      if (source === "local") {
        setPage(1);
      }
      setReloadTick((current) => current + 1);
    } catch (deleteError) {
      setError(deleteError instanceof Error ? deleteError.message : "Delete failed.");
    } finally {
      setSubmitting(false);
    }
  }

  function startEdit(record: EntityRecord) {
    const recordId = String(record.id ?? "");
    setEditingId(recordId);
    setFormData(seedFormData(entity, record));
    setFeedback(null);
    setError(null);
  }

  function handleLimitChange(nextLimit: number) {
    setLimit(nextLimit);
    setPage(1);
    setCursor(null);
    setNextCursor(null);
    setCursorHistory([]);
  }

  function moveNextPage() {
    if (source === "local") {
      setPage((current) => current + 1);
      return;
    }

    if (!nextCursor) {
      return;
    }

    setCursorHistory((current) => (cursor ? [...current, cursor] : [...current, ""]));
    setCursor(nextCursor);
  }

  function movePreviousPage() {
    if (source === "local") {
      setPage((current) => Math.max(1, current - 1));
      return;
    }

    setCursorHistory((current) => {
      const nextHistory = [...current];
      const previousCursor = nextHistory.pop() ?? "";
      setCursor(previousCursor || null);
      return nextHistory;
    });
  }

  const config = getEntityConfig(entity);

  return (
    <section className="rounded-3xl border border-slate-200 bg-white p-5 shadow-[0_20px_60px_-40px_rgba(15,23,42,0.4)]">
      <div className="mb-5 flex flex-col gap-4 border-b border-slate-200 pb-5">
        <div className="flex flex-col gap-3 lg:flex-row lg:items-center lg:justify-between">
          <div>
            <p className="text-xs font-semibold uppercase tracking-[0.25em] text-slate-500">
              {titleFromSource(source)}
            </p>
            <h2 className="text-2xl font-semibold tracking-tight text-slate-900">
              {config.label} manager
            </h2>
          </div>

          <div className="flex flex-wrap items-center gap-3">
            <label className="flex items-center gap-2 text-sm text-slate-700">
              <span>Entity</span>
              <select
                value={entity}
                onChange={(event) => handleEntityChange(event.target.value as EntityKey)}
                className="rounded-full border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 outline-none transition focus:border-sky-500"
              >
                {ENTITY_CONFIGS.map((item) => (
                  <option key={item.key} value={item.key}>
                    {item.label}
                  </option>
                ))}
              </select>
            </label>

            <label className="flex items-center gap-2 text-sm text-slate-700">
              <span>Limit</span>
              <select
                value={limit}
                onChange={(event) => handleLimitChange(Number(event.target.value))}
                className="rounded-full border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 outline-none transition focus:border-sky-500"
              >
                {[5, 10, 20].map((value) => (
                  <option key={value} value={value}>
                    {value}
                  </option>
                ))}
              </select>
            </label>

            <label className="flex items-center gap-2 text-sm text-slate-700">
              <input
                type="checkbox"
                checked={includeDeleted}
                onChange={(event) => {
                  setIncludeDeleted(event.target.checked);
                  setPage(1);
                  setCursor(null);
                  setCursorHistory([]);
                }}
                className="h-4 w-4 rounded border-slate-300 text-slate-900"
              />
              <span>Show deleted</span>
            </label>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-3 text-sm text-slate-600">
          <button
            type="button"
            onClick={movePreviousPage}
            disabled={!hasPrevious || loading}
            className="rounded-full border border-slate-300 px-3 py-1.5 font-medium text-slate-800 transition hover:border-slate-400 disabled:cursor-not-allowed disabled:opacity-40"
          >
            Previous
          </button>
          <button
            type="button"
            onClick={moveNextPage}
            disabled={!hasNext || loading}
            className="rounded-full border border-slate-300 px-3 py-1.5 font-medium text-slate-800 transition hover:border-slate-400 disabled:cursor-not-allowed disabled:opacity-40"
          >
            Next
          </button>
          {source === "local" ? (
            <span>
              Page {page} of {pages || 1} · Total {total}
            </span>
          ) : (
            <span>Cursor pagination · {cursor ? "Not on first page" : "First page"}</span>
          )}
        </div>
      </div>

      <div className="grid gap-6">
        <form
          onSubmit={handleSubmit}
          className="space-y-4 rounded-2xl border border-slate-200 bg-slate-50 p-4"
        >
          <div className="flex items-center justify-between">
            <div>
              <h3 className="text-lg font-semibold text-slate-900">
                {editingId ? `Edit ${config.label}` : `Create ${config.label}`}
              </h3>
              <p className="text-sm text-slate-600">
                Fields follow the current request body for this entity.
              </p>
            </div>
            {editingId && (
              <button
                type="button"
                onClick={resetForm}
                className="rounded-full border border-slate-300 px-3 py-1.5 text-sm font-medium text-slate-700 transition hover:border-slate-400"
              >
                Cancel
              </button>
            )}
          </div>

          <div className="grid gap-3">
            {config.fields
              .filter((field) => !editingId || field.includeOnEdit)
              .map((field) => (
                <label key={field.key} className="grid gap-1.5 text-sm text-slate-700">
                  <span className="font-medium text-slate-800">
                    {field.label}
                    {!editingId && field.requiredOnCreate ? " *" : ""}
                  </span>
                  {field.type === "select" ? (
                    <select
                      required={!editingId && field.requiredOnCreate}
                      value={formData[field.key] ?? ""}
                      onChange={(event) =>
                        setFormData((current) => ({ ...current, [field.key]: event.target.value }))
                      }
                      className="rounded-2xl border border-slate-300 bg-white px-3 py-2 text-slate-900 outline-none transition focus:border-sky-500"
                    >
                      <option value="">Select stage</option>
                      {field.options?.map((option) => (
                        <option key={option} value={option}>
                          {option}
                        </option>
                      ))}
                    </select>
                  ) : (
                    <input
                      required={!editingId && field.requiredOnCreate}
                      type={field.type}
                      value={formData[field.key] ?? ""}
                      onChange={(event) =>
                        setFormData((current) => ({ ...current, [field.key]: event.target.value }))
                      }
                      placeholder={field.placeholder}
                      className="rounded-2xl border border-slate-300 bg-white px-3 py-2 text-slate-900 outline-none transition focus:border-sky-500"
                    />
                  )}
                </label>
              ))}
          </div>

          <div className="flex flex-wrap items-center gap-3">
            <button
              type="submit"
              disabled={submitting}
              className="rounded-full bg-sky-700 px-4 py-2 text-sm font-semibold text-white transition hover:bg-sky-600 disabled:cursor-not-allowed disabled:bg-sky-300"
            >
              {submitting ? "Saving..." : editingId ? "Save changes" : "Create"}
            </button>
            {feedback && <p className="text-sm text-emerald-700">{feedback}</p>}
            {error && <p className="text-sm text-rose-700">{error}</p>}
          </div>
        </form>

        <div className="space-y-3">
          {error && (
            <div className="rounded-2xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-800">
              {error}
            </div>
          )}
          {loading ? (
            <div className="rounded-2xl border border-dashed border-slate-300 bg-slate-50 px-4 py-10 text-center text-sm text-slate-500">
              Loading records...
            </div>
          ) : items.length === 0 ? (
            <div className="rounded-2xl border border-dashed border-slate-300 bg-slate-50 px-4 py-10 text-center text-sm text-slate-500">
              No records found for this entity.
            </div>
          ) : (
            items.map((record) => (
              <article
                key={String(record.id)}
                className="rounded-2xl border border-slate-200 bg-white p-4 shadow-[0_14px_40px_-34px_rgba(15,23,42,0.5)]"
              >
                <div className="flex flex-col gap-3">
                  <div className="space-y-2">
                    <h3 className="text-base font-semibold text-slate-900">
                      {config.summary.map((field) => formatValue(record[field])).find((value) => value !== "—") ?? String(record.id)}
                    </h3>
                    <dl className="grid gap-1 text-sm text-slate-600">
                      {config.summary.map((field) => (
                        <div key={field} className="flex gap-2">
                          <dt className="min-w-24 font-medium text-slate-700">{field}</dt>
                          <dd>{formatValue(record[field])}</dd>
                        </div>
                      ))}
                      {"contact_ids" in record && (
                        <div className="flex gap-2">
                          <dt className="min-w-24 font-medium text-slate-700">contact_ids</dt>
                          <dd>{formatValue(record.contact_ids)}</dd>
                        </div>
                      )}
                    </dl>
                  </div>

                  <div className="flex flex-wrap gap-2">
                    <button
                      type="button"
                      onClick={() => startEdit(record)}
                      className="rounded-full border border-slate-300 px-3 py-1.5 text-sm font-medium text-slate-800 transition hover:border-slate-400"
                    >
                      Edit
                    </button>
                    <button
                      type="button"
                      onClick={() => handleDelete(String(record.id))}
                      className="rounded-full border border-rose-200 px-3 py-1.5 text-sm font-medium text-rose-700 transition hover:border-rose-300"
                    >
                      Delete
                    </button>
                  </div>
                </div>

                <div className="mt-3 flex flex-wrap gap-2 text-xs text-slate-500">
                  <span className="rounded-full bg-slate-100 px-2 py-1">id: {String(record.id)}</span>
                  {"updated_at" in record && (
                    <span className="rounded-full bg-slate-100 px-2 py-1">
                      updated: {formatValue(record.updated_at)}
                    </span>
                  )}
                  {"deleted_at" in record && record.deleted_at && (
                    <span className="rounded-full bg-amber-100 px-2 py-1 text-amber-800">
                      deleted: {formatValue(record.deleted_at)}
                    </span>
                  )}
                  {"external_id" in record && record.external_id && (
                    <span className="rounded-full bg-sky-100 px-2 py-1 text-sky-800">
                      external: {formatValue(record.external_id)}
                    </span>
                  )}
                  {"needs_sync" in record && (
                    <span className="rounded-full bg-indigo-100 px-2 py-1 text-indigo-800">
                      needs_sync: {formatValue(record.needs_sync)}
                    </span>
                  )}
                  {"needs_review" in record && (
                    <span className="rounded-full bg-violet-100 px-2 py-1 text-violet-800">
                      needs_review: {formatValue(record.needs_review)}
                    </span>
                  )}
                </div>
              </article>
            ))
          )}
        </div>
      </div>
    </section>
  );
}

export { SyncDashboard };
