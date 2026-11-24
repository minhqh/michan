import { API_ENDPOINTS } from "../api/endpoints";
import { apiClient } from "../api/client";

const DEFAULT_LIMIT = 20;

function toLegacyMockStatus(status) {
  if (status === "RESOLVED") return "acknowledged";
  if (status === "ACTIVE") return "active";
  return "all";
}

export const alertService = {
  getAlerts({ status = "ACTIVE", limit = DEFAULT_LIMIT, offset = 0 } = {}) {
    const query = new URLSearchParams({
      status,
      limit: String(limit),
      offset: String(offset),
    });
    return apiClient.get(
      `${API_ENDPOINTS.alerts}?${query.toString()}`,
      "getAlerts",
      { status: toLegacyMockStatus(status) },
    );
  },
};
