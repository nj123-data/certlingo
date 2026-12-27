export const API_BASE = "http://localhost:8000";

/**
 * Turn a thrown error into a message a person can act on.
 * A browser "Failed to fetch" (TypeError) means the request never got a
 * response: the backend is stopped, on another port, or blocked by CORS.
 */
export function describeError(err: unknown, fallback: string): string {
  if (err instanceof TypeError) {
    return `Can't reach the backend at ${API_BASE}. Check that it is running on port 8000 (see the "Backend" indicator at the top), then try again.`;
  }
  return err instanceof Error ? err.message : fallback;
}
