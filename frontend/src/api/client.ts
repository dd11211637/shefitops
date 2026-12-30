export interface AuthUser {
  id: number;
  username: string;
  role: "admin" | "operator";
  allowed_store_ids: number[];
}

export class ApiError extends Error {
  status: number;
  errorCode: string;
  traceId: string;

  constructor(status: number, errorCode: string, message: string, traceId: string) {
    super(message);
    this.status = status;
    this.errorCode = errorCode;
    this.traceId = traceId;
  }
}

const TOKEN_KEY = "shefitops_token";
const USER_KEY = "shefitops_user";

export function getStoredToken(): string | null {
  return localStorage.getItem(TOKEN_KEY);
}

export function getStoredUser(): AuthUser | null {
  const raw = localStorage.getItem(USER_KEY);
  if (!raw) return null;
  try {
    return JSON.parse(raw) as AuthUser;
  } catch {
    return null;
  }
}

export function setAuthSession(token: string, user: AuthUser): void {
  localStorage.setItem(TOKEN_KEY, token);
  localStorage.setItem(USER_KEY, JSON.stringify(user));
}

export function clearAuthSession(): void {
  localStorage.removeItem(TOKEN_KEY);
  localStorage.removeItem(USER_KEY);
}

export async function apiRequest<T>(
  path: string,
  options: RequestInit = {}
): Promise<T> {
  const token = getStoredToken();
  const headers: Record<string, string> = {
    "Content-Type": "application/json",
    ...(options.headers as Record<string, string> | undefined),
  };
  if (token) {
    headers["Authorization"] = `Bearer ${token}`;
  }

  const resp = await fetch(path, { ...options, headers });
  const text = await resp.text();
  const data = text ? JSON.parse(text) : {};

  if (!resp.ok) {
    if (resp.status === 401) {
      clearAuthSession();
    }
    throw new ApiError(
      resp.status,
      data.error_code || "REQUEST_FAILED",
      data.message || resp.statusText,
      data.trace_id || resp.headers.get("X-Trace-ID") || "-"
    );
  }
  return data as T;
}

export async function loginApi(
  username: string,
  password: string
): Promise<{ access_token: string; user: AuthUser }> {
  const res = await apiRequest<{ access_token: string; user: AuthUser }>("/api/auth/login", {
    method: "POST",
    body: JSON.stringify({ username, password }),
  });
  setAuthSession(res.access_token, res.user);
  return res;
}
