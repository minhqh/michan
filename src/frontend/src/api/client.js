import { mockApi } from "./mockApi";

const USE_MOCK_API = import.meta.env.VITE_USE_MOCK_API !== "false";
const API_BASE_URL = (
  import.meta.env.VITE_API_BASE_URL || "http://localhost:3000"
).replace(/\/$/, "");

async function request(path, options = {}) {
  const response = await fetch(`${API_BASE_URL}${path}`, {
    ...options,
    headers: {
      "Content-Type": "application/json",
      ...(options.headers || {}),
    },
  });
  let body;
  try {
    body = await response.json();
  } catch {
    body = null;
  }
  if (!response.ok) {
    throw new Error(
      body?.error?.message ||
        body?.message ||
        `Yêu cầu thất bại (HTTP ${response.status}).`,
    );
  }
  return body;
}

export const apiClient = {
  get(path, mockMethod, ...mockArgs) {
    return USE_MOCK_API ? mockApi[mockMethod](...mockArgs) : request(path);
  },
  post(path, payload, mockMethod, ...mockArgs) {
    return USE_MOCK_API
      ? mockApi[mockMethod](...mockArgs)
      : request(path, { method: "POST", body: JSON.stringify(payload) });
  },
  put(path, payload, mockMethod, ...mockArgs) {
    return USE_MOCK_API
      ? mockApi[mockMethod](...mockArgs)
      : request(path, { method: "PUT", body: JSON.stringify(payload) });
  },
};

export const isMockApiEnabled = USE_MOCK_API;
