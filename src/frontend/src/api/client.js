import { mockApi } from "./mockApi";

const USE_MOCK_API = import.meta.env.VITE_USE_MOCK_API !== "false";
const DASHBOARD_API_ENABLED =
  import.meta.env.VITE_DASHBOARD_API_ENABLED === "true";
const HISTORY_API_ENABLED =
  import.meta.env.VITE_HISTORY_API_ENABLED === "true";
const DEVICE_COMMANDS_API_ENABLED =
  import.meta.env.VITE_COMMANDS_API_ENABLED === "true";
const SETTINGS_API_ENABLED =
  import.meta.env.VITE_SETTINGS_API_ENABLED === "true";
const ALERTS_SUGGESTIONS_API_ENABLED =
  import.meta.env.VITE_ALERTS_SUGGESTIONS_API_ENABLED === "true";
const VOICE_API_ENABLED = import.meta.env.VITE_VOICE_API_ENABLED === "true";
const USERS_API_ENABLED = import.meta.env.VITE_USERS_API_ENABLED === "true";
const REALTIME_API_ENABLED = import.meta.env.VITE_REALTIME_API_ENABLED === "true";
const API_BASE_URL = (
  import.meta.env.VITE_API_BASE_URL || "http://127.0.0.1:8000"
).replace(/\/$/, "");
const API_TIMEOUT_MS = Math.max(
  1000,
  Number.parseInt(import.meta.env.VITE_API_TIMEOUT_MS || "15000", 10) || 15000,
);

// Backend sessions are opaque Bearer tokens. Keep them in page memory only:
// a refresh intentionally requires the user to sign in again.
let accessToken = null;
// Shared in-tab cooldown for automatic and manual GET reads after a 429.
let getRateLimitedUntil = 0;

const AUTH_ROUTES = new Map([
  ["/api/v1/auth/login", new Set(["POST"])],
  ["/api/v1/auth/me", new Set(["GET"])],
  ["/api/v1/auth/logout", new Set(["POST"])],
]);

const DASHBOARD_GET_ROUTES = new Set([
  "/api/v1/gateways",
  "/api/v1/devices",
  "/api/v1/sensors/latest",
]);
const HISTORY_GET_ROUTES = new Set([
  "/api/v1/sensor-logs",
  "/api/v1/sensor-history/chart",
]);
const COMMAND_POST_ROUTES = new Set(["/api/v1/commands"]);
const COMMAND_LOG_GET_ROUTES = new Set(["/api/v1/command-logs"]);
const SETTINGS_ROUTE = "/api/v1/system-settings";
const ALERTS_ROUTE = "/api/v1/alerts";
const SUGGESTIONS_ROUTE = "/api/v1/suggestions";
const SUGGESTION_DECISION_PATTERN =
  /^\/api\/v1\/suggestions\/[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\/decision$/i;
const VOICE_ROUTE = "/api/v1/voice-commands";
const USERS_ROUTE = "/api/v1/users";
const USER_ROLE_PATTERN =
  /^\/api\/v1\/users\/[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\/role$/i;
const DEVICE_READ_ROUTES = new Set(["/api/v1/devices", "/api/v1/gateways"]);
const COMMAND_ID_PATTERN =
  /^\/api\/v1\/commands\/[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

function routePath(path) {
  return String(path).split("?", 1)[0];
}

function retryAfterToMilliseconds(value) {
  if (value === null || value === undefined || value === "") return 1000;
  const seconds = Number(value);
  if (Number.isFinite(seconds) && seconds >= 0) return seconds * 1000;
  const timestamp = Date.parse(String(value));
  if (Number.isFinite(timestamp)) return Math.max(0, timestamp - Date.now());
  return 1000;
}

function isEnabledBackendRoute(method, path) {
  const normalizedMethod = String(method || "GET").toUpperCase();
  const pathname = routePath(path);
  const authMethods = AUTH_ROUTES.get(pathname);

  if (authMethods?.has(normalizedMethod)) return true;
  if (
    DASHBOARD_API_ENABLED &&
    normalizedMethod === "GET" &&
    DASHBOARD_GET_ROUTES.has(pathname)
  ) {
    return true;
  }

  if (
    HISTORY_API_ENABLED &&
    normalizedMethod === "GET" &&
    HISTORY_GET_ROUTES.has(pathname)
  ) {
    return true;
  }

  if (
    SETTINGS_API_ENABLED &&
    pathname === SETTINGS_ROUTE &&
    (normalizedMethod === "GET" || normalizedMethod === "PATCH")
  ) {
    return true;
  }

  if (ALERTS_SUGGESTIONS_API_ENABLED) {
    if (
      normalizedMethod === "GET" &&
      (pathname === ALERTS_ROUTE || pathname === SUGGESTIONS_ROUTE)
    ) {
      return true;
    }
    if (
      normalizedMethod === "POST" &&
      SUGGESTION_DECISION_PATTERN.test(pathname)
    ) {
      return true;
    }
  }

  if (
    VOICE_API_ENABLED &&
    normalizedMethod === "POST" &&
    pathname === VOICE_ROUTE
  ) {
    return true;
  }

  if (USERS_API_ENABLED) {
    if (pathname === USERS_ROUTE && ["GET", "POST"].includes(normalizedMethod)) {
      return true;
    }
    if (normalizedMethod === "PATCH" && USER_ROLE_PATTERN.test(pathname)) {
      return true;
    }
  }

  if (DEVICE_COMMANDS_API_ENABLED) {
    if (normalizedMethod === "POST" && COMMAND_POST_ROUTES.has(pathname)) {
      return true;
    }
    if (normalizedMethod === "GET" && COMMAND_ID_PATTERN.test(pathname)) {
      return true;
    }
    if (normalizedMethod === "GET" && COMMAND_LOG_GET_ROUTES.has(pathname)) {
      return true;
    }
    if (normalizedMethod === "GET" && DEVICE_READ_ROUTES.has(pathname)) {
      return true;
    }
  }

  return false;
}

export class ApiError extends Error {
  constructor(
    message,
    {
      status = 0,
      code = "API_ERROR",
      detail = null,
      requestId = null,
      errors = [],
      retryAfter = null,
      contentType = null,
      body = null,
      type = null,
      title = null,
      instance = null,
    } = {},
  ) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
    this.detail = detail;
    this.requestId = requestId;
    this.errors = Array.isArray(errors) ? errors : [];
    this.retryAfter = retryAfter;
    this.contentType = contentType;
    this.body = body;
    this.type = type;
    this.title = title;
    this.instance = instance;
  }
}

export function setAccessToken(token) {
  accessToken = typeof token === "string" && token.trim() ? token : null;
}

export function getAccessToken() {
  return accessToken;
}

export function clearAccessToken() {
  accessToken = null;
}

function notifySessionExpired() {
  clearAccessToken();
  if (typeof window !== "undefined") {
    window.dispatchEvent(new CustomEvent("michan:auth-expired"));
  }
}

async function readResponseBody(response) {
  if (response.status === 204 || response.status === 205) return null;

  const raw = await response.text();
  if (!raw) return null;

  try {
    return JSON.parse(raw);
  } catch {
    return { detail: raw };
  }
}

async function requestHttp(path, options = {}) {
  const {
    auth = true,
    timeoutMs = API_TIMEOUT_MS,
    headers: customHeaders = {},
    signal: externalSignal,
    ...fetchOptions
  } = options;
  const method = String(fetchOptions.method || "GET").toUpperCase();

  if (!isEnabledBackendRoute(method, path)) {
    throw new ApiError(
      "API này chưa nằm trong phạm vi tích hợp Backend hiện tại. Module này vẫn dùng Mock API.",
      { code: "API_FEATURE_NOT_INTEGRATED" },
    );
  }

  if (method === "GET" && Date.now() < getRateLimitedUntil) {
    const remainingSeconds = Math.ceil((getRateLimitedUntil - Date.now()) / 1000);
    throw new ApiError(
      "Backend đang tạm giới hạn yêu cầu đọc. Hãy chờ hết thời gian Retry-After trước khi tải lại.",
      {
        status: 429,
        code: "RATE_LIMITED",
        retryAfter: String(remainingSeconds),
      },
    );
  }

  const controller = new AbortController();
  let timedOut = false;
  const timeoutId = setTimeout(() => {
    timedOut = true;
    controller.abort();
  }, timeoutMs);

  const abortFromCaller = () => controller.abort(externalSignal?.reason);
  if (externalSignal) {
    if (externalSignal.aborted) abortFromCaller();
    else externalSignal.addEventListener("abort", abortFromCaller, { once: true });
  }

  const headers = {
    Accept: "application/json, application/problem+json",
    ...customHeaders,
  };

  let body = fetchOptions.body;
  if (body !== undefined && body !== null && typeof body !== "string") {
    body = JSON.stringify(body);
    headers["Content-Type"] = "application/json";
  } else if (typeof body === "string" && !headers["Content-Type"]) {
    headers["Content-Type"] = "application/json";
  }

  if (auth && accessToken) {
    headers.Authorization = `Bearer ${accessToken}`;
  }

  try {
    const response = await fetch(`${API_BASE_URL}${path}`, {
      ...fetchOptions,
      method,
      body,
      headers,
      signal: controller.signal,
      credentials: "omit",
      cache: "no-store",
    });
    const responseBody = await readResponseBody(response);

    if (!response.ok) {
      if (response.status === 401 && auth && accessToken) {
        notifySessionExpired();
      }

      const retryAfter =
        response.headers.get("Retry-After") || responseBody?.retry_after || null;
      if (response.status === 429 && method === "GET") {
        const cooldownMs = retryAfterToMilliseconds(retryAfter);
        getRateLimitedUntil = Math.max(
          getRateLimitedUntil,
          Date.now() + cooldownMs,
        );
      }

      const contentType = response.headers.get("Content-Type");
      throw new ApiError(
        responseBody?.detail ||
          responseBody?.title ||
          responseBody?.message ||
          `Yêu cầu thất bại (HTTP ${response.status}).`,
        {
          status: response.status,
          code: responseBody?.code || "HTTP_ERROR",
          detail: responseBody?.detail || null,
          requestId: responseBody?.request_id || null,
          errors: responseBody?.errors || [],
          retryAfter,
          contentType,
          body: responseBody,
          type: responseBody?.type || null,
          title: responseBody?.title || null,
          instance: responseBody?.instance || null,
        },
      );
    }

    return responseBody;
  } catch (error) {
    if (error instanceof ApiError) throw error;
    if (timedOut) {
      throw new ApiError("Backend không phản hồi trong thời gian cho phép.", {
        code: "NETWORK_TIMEOUT",
      });
    }
    if (controller.signal.aborted) {
      throw new ApiError("Yêu cầu đã bị hủy.", { code: "REQUEST_ABORTED" });
    }
    throw new ApiError(
      "Không thể kết nối Backend. Hãy kiểm tra URL, trạng thái triển khai và cấu hình CORS.",
      { code: "NETWORK_ERROR", detail: error?.message || null },
    );
  } finally {
    clearTimeout(timeoutId);
    externalSignal?.removeEventListener("abort", abortFromCaller);
  }
}

function callMock(method, args) {
  const handler = mockApi[method];
  if (typeof handler !== "function") {
    throw new ApiError(`Mock API chưa triển khai hàm ${method}.`, {
      code: "MOCK_HANDLER_MISSING",
    });
  }
  return handler(...args);
}

function callBackendOrMock(method, path, mockMethod, mockArgs, options = {}) {
  if (!USE_MOCK_API && isEnabledBackendRoute(method, path)) {
    return requestHttp(path, { ...options, method });
  }
  return callMock(mockMethod, mockArgs);
}

export const apiClient = {
  // Direct HTTP entry point is used by Auth and explicitly integrated services.
  request: requestHttp,

  get(path, mockMethod, ...mockArgs) {
    return callBackendOrMock("GET", path, mockMethod, mockArgs);
  },

  post(path, payload, mockMethod, ...mockArgs) {
    return callBackendOrMock("POST", path, mockMethod, mockArgs, {
      body: payload,
    });
  },

  patch(path, payload, mockMethod, ...mockArgs) {
    return callBackendOrMock("PATCH", path, mockMethod, mockArgs, {
      body: payload,
    });
  },

  put(path, payload, mockMethod, ...mockArgs) {
    return callBackendOrMock("PUT", path, mockMethod, mockArgs, {
      body: payload,
    });
  },

  delete(path, mockMethod, ...mockArgs) {
    return callBackendOrMock("DELETE", path, mockMethod, mockArgs);
  },
};

export const isMockApiEnabled = USE_MOCK_API;
export const isDashboardApiEnabled = !USE_MOCK_API && DASHBOARD_API_ENABLED;
export const isHistoryApiEnabled = !USE_MOCK_API && HISTORY_API_ENABLED;
export const isDeviceCommandsApiEnabled =
  !USE_MOCK_API && DEVICE_COMMANDS_API_ENABLED;
export const isSettingsApiEnabled = !USE_MOCK_API && SETTINGS_API_ENABLED;
export const isAlertsSuggestionsApiEnabled =
  !USE_MOCK_API && ALERTS_SUGGESTIONS_API_ENABLED;
// Kept as a compatibility export for App/older code; readiness now means the
// Dashboard v1.0.0 read adapters are enabled, not that every feature is live.
export const isApiIntegrationReady = isDashboardApiEnabled;
export const apiBaseUrl = API_BASE_URL;

export const isVoiceApiEnabled = !USE_MOCK_API && VOICE_API_ENABLED;

export const isUsersApiEnabled = !USE_MOCK_API && USERS_API_ENABLED;
export const isRealtimeApiEnabled = !USE_MOCK_API && REALTIME_API_ENABLED;
