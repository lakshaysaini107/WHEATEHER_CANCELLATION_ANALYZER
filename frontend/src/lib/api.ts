const API_BASE = process.env.NEXT_PUBLIC_API_BASE_URL || "";

export interface FilterParams {
  city?: string;
  segment?: string;
  channel?: string;
  rain_mm: number;
  heat_c: number;
  cold_c: number;
}

export function buildQueryString(
  params: Record<string, string | number | undefined | null>
): string {
  const qs = new URLSearchParams();
  Object.entries(params).forEach(([key, val]) => {
    if (val !== undefined && val !== null && val !== "" && !String(val).startsWith("All ")) {
      qs.set(key, String(val));
    }
  });
  const str = qs.toString();
  return str ? `?${str}` : "";
}

export async function apiGet<T>(
  path: string,
  params: Record<string, string | number | undefined | null> = {}
): Promise<T> {
  const url = `${API_BASE}${path}${buildQueryString(params)}`;
  const res = await fetch(url, { cache: "no-store" });
  if (!res.ok) {
    let detail = `Request failed (${res.status})`;
    try {
      const body = await res.json();
      if (body?.detail) detail = String(body.detail);
    } catch {
      // ignore JSON parse error on error response
    }
    throw new Error(detail);
  }
  return res.json() as Promise<T>;
}

export async function apiPost<T>(path: string, body: Record<string, unknown> = {}): Promise<T> {
  const url = `${API_BASE}${path}`;
  const res = await fetch(url, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  if (!res.ok) {
    throw new Error(`Refresh failed (${res.status})`);
  }
  return res.json() as Promise<T>;
}

export function getBookingsCsvUrl(
  params: Record<string, string | number | undefined | null>
): string {
  return `${API_BASE}/api/bookings${buildQueryString({ ...params, format: "csv" })}`;
}
