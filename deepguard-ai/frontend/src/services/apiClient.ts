const API_BASE = import.meta.env.VITE_API_URL || import.meta.env.VITE_API_BASE || 'http://localhost:8000';

/** A failed request, with a message that can be shown to the user. */
export class ApiError extends Error {}

/** FastAPI puts the reason for a rejected request in `detail`. */
async function readErrorMessage(response: Response): Promise<string> {
  try {
    const body: unknown = await response.json();
    if (body && typeof body === 'object') {
      const { detail, error } = body as { detail?: unknown; error?: unknown };
      if (typeof detail === 'string') return detail;
      if (typeof error === 'string') return error;
    }
  } catch {
    // The body was not JSON: use the status instead.
  }
  return `The server returned an error (HTTP ${response.status}).`;
}

export async function postForm<T>(path: string, form: FormData): Promise<T> {
  let response: Response;
  try {
    response = await fetch(`${API_BASE}${path}`, { method: 'POST', body: form });
  } catch {
    throw new ApiError(`Cannot reach the analysis server at ${API_BASE}. Check that the backend is running.`);
  }
  if (!response.ok) throw new ApiError(await readErrorMessage(response));
  try {
    return (await response.json()) as T;
  } catch {
    throw new ApiError('The analysis server sent a reply that could not be read.');
  }
}
