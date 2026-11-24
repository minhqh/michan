import {
  ApiError,
  apiClient,
  isAlertsSuggestionsApiEnabled,
} from "../api/client";
import { API_ENDPOINTS } from "../api/endpoints";

const DEFAULT_LIMIT = 20;

function requireBackendFeature() {
  if (!isAlertsSuggestionsApiEnabled) {
    throw new ApiError(
      "Suggestions chưa được bật cho Backend. Hãy kiểm tra VITE_ALERTS_SUGGESTIONS_API_ENABLED.",
      { code: "API_FEATURE_NOT_INTEGRATED" },
    );
  }
}

export const suggestionService = {
  getAll({ status = "PENDING", limit = DEFAULT_LIMIT, offset = 0 } = {}) {
    requireBackendFeature();
    const query = new URLSearchParams({
      status,
      limit: String(limit),
      offset: String(offset),
    });
    return apiClient.get(`${API_ENDPOINTS.suggestions}?${query.toString()}`);
  },

  decide(suggestionId, { decision }) {
    requireBackendFeature();
    if (!suggestionId || !["CONFIRM", "DECLINE"].includes(decision)) {
      throw new ApiError("Quyết định suggestion không hợp lệ.", {
        code: "INVALID_SUGGESTION_DECISION",
      });
    }
    return apiClient.post(
      API_ENDPOINTS.suggestionDecision(suggestionId),
      { decision },
    );
  },
};
