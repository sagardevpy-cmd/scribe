import { isApiError } from "../../api/client";

export function errorText(error: unknown): string {
  if (isApiError(error, "forbidden") || (isApiError(error) && error.status === 403)) return "You do not have permission to do this.";
  if (isApiError(error) && (error.status === 404 || error.status === 405) && error.code !== "not_found")
    return "This feature is not available on the server yet.";
  return error instanceof Error ? error.message : "Something went wrong.";
}

export function problemsOf(error: unknown): string[] {
  if (!isApiError(error)) return [];
  const raw = error.details["problems"];
  if (!Array.isArray(raw)) return [];
  return raw.map((p) => (typeof p === "string" ? p : p && typeof p === "object" && "message" in p ? String((p as { message: unknown }).message) : JSON.stringify(p)));
}
