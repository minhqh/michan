// HTTP routes documented by Mi-chan Backend HTTP contract v1.0.0.
// Legacy routes remain for Mock-only modules until their integration phases.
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
  voice: "/api/voice-command",
  commandLogs: "/api/v1/command-logs",
  alerts: "/api/alerts",
  acknowledgeAlert: (alertId) =>
    `/api/alerts/${encodeURIComponent(alertId)}/acknowledge`,
  settings: "/api/settings",
};
