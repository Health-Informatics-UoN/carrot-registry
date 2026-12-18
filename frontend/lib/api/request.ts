import "server-only";

import { apiUrl } from "@/constants";
import { getAccessToken } from "@/auth/session";
import { ApiError } from "./error";

interface RequestOptions {
  method?: string;
  headers?: Record<string, string>;
  body?: BodyInit;
  download?: boolean;
  cache?: RequestCache;
  next?: { revalidate: number };
  // false: send no token, e.g. for public reads that must not vary by user.
  auth?: boolean;
}

/**
 * Calls the CR API (`/api/{url}`) from the server, with the signed-in user's
 * Keycloak token when there is one. Throws ApiError on a non-2xx response.
 */
const request = async <T>(url: string, options: RequestOptions = {}): Promise<T> => {
  const headers: Record<string, string> = { ...(options.headers || {}) };

  if (options.auth !== false) {
    const token = await getAccessToken();
    if (token) headers.Authorization = `Bearer ${token}`;
  }

  const response = await fetch(`${apiUrl}/api/${url}`, {
    method: options.method || "GET",
    headers,
    body: options.body,
    cache: options.cache,
    next: options.next,
  });
  const contentType = response.headers.get("Content-Type");

  if (!response.ok) {
    let errorMessage = "An error occurred";
    let errorData: unknown;
    if (contentType && contentType.includes("application/json")) {
      try {
        const errorResponse = await response.json();
        errorData = errorResponse;
        if (Array.isArray(errorResponse)) {
          errorMessage = errorResponse.join(" * ");
        } else {
          errorMessage = errorResponse.detail || errorResponse.error || errorMessage;
        }
      } catch {
        errorMessage = "Failed to parse error response";
      }
    }
    throw new ApiError(errorMessage, response.status, errorData);
  }

  if (options.download) {
    return response.blob() as unknown as T;
  }
  if (response.status === 204) {
    return {} as T;
  }
  if (contentType && contentType.includes("application/json")) {
    return response.json();
  }
  return response.text() as unknown as T;
};

export default request;
