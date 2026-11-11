// Proposed API contract for Mi-chan. Confirm paths and payloads with the backend team later.
export const API_ENDPOINTS = {
  sensors: {
    current: "/api/sensors/current",
    history: "/api/sensors/history",
    logs: "/api/sensors/logs",
  },
  devices: {
    list: "/api/devices",
    detail: (deviceId) => `/api/devices/${encodeURIComponent(deviceId)}`,
    command: (deviceId) =>
      `/api/devices/${encodeURIComponent(deviceId)}/command`,
  },
  voice: "/api/voice-command",
  commandHistory: "/api/commands/history",
  alerts: "/api/alerts",
  acknowledgeAlert: (alertId) =>
    `/api/alerts/${encodeURIComponent(alertId)}/acknowledge`,
  settings: "/api/settings",
};
