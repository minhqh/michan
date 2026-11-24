import { API_ENDPOINTS } from "../api/endpoints";
import { apiClient, isDeviceCommandsApiEnabled } from "../api/client";

const ALLOWED_FILTERS = new Set(["from", "to", "device_id", "status", "limit", "offset"]);

function validateResponse(value) {
  if (
    !value ||
    !Array.isArray(value.items) ||
    !Number.isInteger(value.total) ||
    !Number.isInteger(value.limit) ||
    !Number.isInteger(value.offset)
  ) {
    throw new Error("Backend trả về Command Log không đúng contract v1.0.0.");
  }
  return value;
}

export const commandHistoryService = {
  async getAll(filters = {}, { signal } = {}) {
    if (!isDeviceCommandsApiEnabled) {
      const error = new Error("Command Log API chưa được bật. Kiểm tra VITE_COMMANDS_API_ENABLED=true.");
      error.code = "COMMAND_LOG_API_DISABLED";
      throw error;
    }

    const query = new URLSearchParams();
    for (const [key, value] of Object.entries(filters)) {
      if (!ALLOWED_FILTERS.has(key) || value === undefined || value === null || value === "") continue;
      query.set(key, String(value));
    }

    const suffix = query.size ? `?${query.toString()}` : "";
    const result = await apiClient.request(`${API_ENDPOINTS.commandLogs}${suffix}`, {
      method: "GET",
      signal,
    });
    return validateResponse(result);
  },
};
