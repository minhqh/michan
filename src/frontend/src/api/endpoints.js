// HTTP routes documented by Mi-chan Backend HTTP contract v1.0.0.
// Legacy routes remain for modules that are still Mock-only.
export const API_ENDPOINTS = {
  dashboard: {
    gateways: "/api/v1/gateways",
    devices: "/api/v1/devices",
    latestSensors: "/api/v1/sensors/latest",
  },
  sensors: {
    current: "/api/sensors/current",
    history: "/api/sensors/history",
    logs: "/api/sensors/logs",
    backendLogs: "/api/v1/sensor-logs",
    backendChart: "/api/v1/sensor-history/chart",
  },
  devices: {
    list: "/api/devices",
    detail: (deviceId) => `/api/devices/${encodeURIComponent(deviceId)}`,
    command: (deviceId) =>
      `/api/devices/${encodeURIComponent(deviceId)}/command`,
  },
  commands: {
    create: "/api/v1/commands",
    detail: (cmdId) => `/api/v1/commands/${encodeURIComponent(cmdId)}`,
  },
  voice: "/api/v1/voice-commands",
  users: "/api/v1/users",
  userRole: (userId) =>
    `/api/v1/users/${encodeURIComponent(userId)}/role`,
  commandLogs: "/api/v1/command-logs",
  alerts: "/api/v1/alerts",
  suggestions: "/api/v1/suggestions",
  suggestionDecision: (suggestionId) =>
    `/api/v1/suggestions/${encodeURIComponent(suggestionId)}/decision`,
  settings: "/api/v1/system-settings",
};
