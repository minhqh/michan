import { API_ENDPOINTS } from "../api/endpoints";
import {
  apiClient,
  isAlertsSuggestionsApiEnabled,
  isMockApiEnabled,
} from "../api/client";

const DEFAULT_LIMIT = 20;

function toLegacyMockStatus(status) {
  if (status === "RESOLVED") return "acknowledged";
  if (status === "ACTIVE") return "active";
  return "all";
}

export const alertService = {
  getAlerts({
    status = "ACTIVE",
    limit = DEFAULT_LIMIT,
    offset = 0,
    signal,
  } = {}) {
    const query = new URLSearchParams({
      status,
      limit: String(limit),
      offset: String(offset),
    });
    const path = `${API_ENDPOINTS.alerts}?${query.toString()}`;

    if (!isMockApiEnabled && isAlertsSuggestionsApiEnabled) {
      return apiClient.request(path, { method: "GET", signal });
    }

    return apiClient.get(
      path,
      "getAlerts",
      { status: toLegacyMockStatus(status) },
    );
  },
};
