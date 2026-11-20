// One typed HTTP client for the whole app.
// - adds the login token to every request
// - turns the API's {"error": {"code", "message"}} into an ApiError and shows a toast
import axios, { AxiosError, type AxiosRequestConfig } from "axios";
import { showToast } from "../components/Toast";

export const API_URL: string = import.meta.env.VITE_API_URL ?? "http://localhost:8000";
const TOKEN_KEY = "vr_token";

export class ApiError extends Error {
  constructor(
    public status: number,
    public code: string,
    message: string,
    public details: Record<string, unknown> = {},
  ) {
    super(message);
  }
}

export function getToken(): string | null {
  try {
    return localStorage.getItem(TOKEN_KEY);
  } catch {
    return null;
  }
}

export function setToken(token: string | null): void {
  try {
    if (token) localStorage.setItem(TOKEN_KEY, token);
    else localStorage.removeItem(TOKEN_KEY);
  } catch {
    /* private mode: the token simply is not remembered */
  }
}

const http = axios.create({ baseURL: API_URL, timeout: 60_000 });

http.interceptors.request.use((config) => {
  const token = getToken();
  if (token) config.headers.Authorization = `Bearer ${token}`;
  return config;
});

function toApiError(err: unknown): ApiError {
  const ax = err as AxiosError<{ error?: { code: string; message: string } & Record<string, unknown> }>;
  const body = ax.response?.data?.error;
  if (body) {
    const { code, message, ...rest } = body;
    return new ApiError(ax.response!.status, code, message, rest);
  }
  if (ax.code === "ECONNABORTED") return new ApiError(0, "TIMEOUT", "The server took too long to answer.");
  return new ApiError(0, "NETWORK", "Cannot reach the server. Is the API running on " + API_URL + "?");
}

// Codes the calling page handles itself, so no toast is shown for them.
const QUIET = new Set(["PRICE_CHANGED"]);

async function request<T>(config: AxiosRequestConfig, quiet = false): Promise<T> {
  try {
    const res = await http.request<T>(config);
    return res.data;
  } catch (err) {
    const apiErr = toApiError(err);
    if (apiErr.status === 401 && apiErr.code !== "BAD_CREDENTIALS") setToken(null);
    if (!quiet && !QUIET.has(apiErr.code)) showToast(apiErr.message, "error");
    throw apiErr;
  }
}

export const api = {
  get: <T>(url: string, params?: Record<string, unknown>, quiet = false) =>
    request<T>({ method: "GET", url, params }, quiet),
  post: <T>(url: string, data?: unknown, quiet = false) => request<T>({ method: "POST", url, data }, quiet),
  patch: <T>(url: string, data?: unknown) => request<T>({ method: "PATCH", url, data }),
};
