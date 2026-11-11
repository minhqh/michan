import { API_ENDPOINTS } from "../api/endpoints";
import { apiClient } from "../api/client";

export const SETTINGS_UPDATED_EVENT = "michan:settings-updated";

// Proposed settings contract. Confirm the exact schema with Backend before
// switching VITE_USE_MOCK_API to false.
export const settingsService = {
  get() {
    return apiClient.get(API_ENDPOINTS.settings, "getSettings");
  },

  async update(settings) {
    if (!settings || typeof settings !== "object" || Array.isArray(settings)) {
      throw new TypeError("Cấu hình gửi đi không hợp lệ.");
    }

    const payload = {
      ...settings,
      voice: { ...(settings.voice || {}) },
      notifications: { ...(settings.notifications || {}) },
    };

    const result = await apiClient.put(
      API_ENDPOINTS.settings,
      payload,
      "updateSettings",
      payload,
    );

    if (result?.success === false) {
      throw new Error(
        result.error?.message || "Không thể lưu cấu hình hệ thống.",
      );
    }

    // Notify pages that consume settings (e.g. Voice Assistant) immediately
    // after the update request succeeds. The page also loads settings on mount.
    const savedSettings = result?.data || payload;
    if (typeof window !== "undefined" && typeof window.dispatchEvent === "function") {
      window.dispatchEvent(
        new CustomEvent(SETTINGS_UPDATED_EVENT, { detail: savedSettings }),
      );
    }

    return result;
  },
};
