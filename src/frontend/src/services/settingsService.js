import { API_ENDPOINTS } from "../api/endpoints";
import {
  ApiError,
  apiClient,
  isMockApiEnabled,
  isSettingsApiEnabled,
} from "../api/client";

const SETTING_FIELDS = [
  "automation_mode",
  "temperature_threshold",
  "away_mode",
  "confirm_override_enabled",
  "max_sensor_age_seconds",
  "suggestion_ttl_seconds",
];

let mockSettings = {
  automation_mode: "Suggest",
  temperature_threshold: 32,
  away_mode: false,
  confirm_override_enabled: true,
  max_sensor_age_seconds: 30,
  suggestion_ttl_seconds: 60,
  settings_version: 1,
  updated_by: "mock-user",
  updated_at: new Date().toISOString(),
  gateway_sync: {
    gateway_id: "mock-gateway",
    status: "SYNCED",
    desired_gateway_version: 1,
    acknowledged_gateway_version: 1,
    last_ack_at: new Date().toISOString(),
  },
};

function clone(value) {
  return JSON.parse(JSON.stringify(value));
}

function invalidResponse(detail) {
  return new ApiError(detail, {
    code: "INVALID_BACKEND_RESPONSE",
    detail,
  });
}

function assertSystemSettings(value) {
  const validMode = value?.automation_mode === "Suggest" || value?.automation_mode === "Auto";
  const validTemperature =
    typeof value?.temperature_threshold === "number" &&
    Number.isFinite(value.temperature_threshold) &&
    value.temperature_threshold >= 0 &&
    value.temperature_threshold <= 50 &&
    Math.abs(value.temperature_threshold * 10 - Math.round(value.temperature_threshold * 10)) < 1e-8;
  const validGatewaySync =
    value?.gateway_sync &&
    typeof value.gateway_sync.gateway_id === "string" &&
    ["PENDING", "SYNCED"].includes(value.gateway_sync.status) &&
    Number.isInteger(value.gateway_sync.desired_gateway_version) &&
    (value.gateway_sync.acknowledged_gateway_version === null ||
      Number.isInteger(value.gateway_sync.acknowledged_gateway_version)) &&
    (value.gateway_sync.last_ack_at === null ||
      typeof value.gateway_sync.last_ack_at === "string");

  if (
    !validMode ||
    !validTemperature ||
    typeof value.away_mode !== "boolean" ||
    typeof value.confirm_override_enabled !== "boolean" ||
    !Number.isInteger(value.max_sensor_age_seconds) ||
    value.max_sensor_age_seconds < 1 ||
    value.max_sensor_age_seconds > 3600 ||
    !Number.isInteger(value.suggestion_ttl_seconds) ||
    value.suggestion_ttl_seconds < 1 ||
    value.suggestion_ttl_seconds > 3600 ||
    !Number.isInteger(value.settings_version) ||
    value.settings_version < 1 ||
    typeof value.updated_by !== "string" ||
    typeof value.updated_at !== "string" ||
    !validGatewaySync
  ) {
    throw invalidResponse("Dữ liệu System Settings Backend trả về không đúng contract v1.0.0.");
  }

  return clone(value);
}

function ensureSettingsApiEnabled() {
  if (!isMockApiEnabled && !isSettingsApiEnabled) {
    throw new ApiError(
      "System Settings chưa được bật trong cấu hình Frontend. Hãy đặt VITE_SETTINGS_API_ENABLED=true và khởi động lại Vite.",
      { code: "API_FEATURE_NOT_INTEGRATED" },
    );
  }
}

function validatePatch(patch) {
  if (!patch || typeof patch !== "object" || Array.isArray(patch)) {
    throw new TypeError("Dữ liệu cấu hình gửi đi không hợp lệ.");
  }
  if (!Number.isInteger(patch.expected_version) || patch.expected_version < 1) {
    throw new TypeError("expected_version phải là số nguyên dương.");
  }
  const fields = Object.keys(patch).filter((key) => key !== "expected_version");
  if (fields.length === 0 || fields.some((key) => !SETTING_FIELDS.includes(key))) {
    throw new TypeError("PATCH phải có expected_version và ít nhất một trường cấu hình hợp lệ.");
  }

  for (const key of fields) {
    const value = patch[key];
    if (value === null || value === undefined) {
      throw new TypeError(`${key} không được để trống.`);
    }
    if (key === "automation_mode" && !["Suggest", "Auto"].includes(value)) {
      throw new TypeError("automation_mode chỉ nhận Suggest hoặc Auto.");
    }
    if (["away_mode", "confirm_override_enabled"].includes(key) && typeof value !== "boolean") {
      throw new TypeError(`${key} phải là giá trị boolean.`);
    }
    if (key === "temperature_threshold") {
      if (
        typeof value !== "number" ||
        !Number.isFinite(value) ||
        value < 0 ||
        value > 50 ||
        Math.abs(value * 10 - Math.round(value * 10)) >= 1e-8
      ) {
        throw new TypeError("Ngưỡng nhiệt độ phải từ 0 đến 50°C và có độ chính xác 0,1°C.");
      }
    }
    if (["max_sensor_age_seconds", "suggestion_ttl_seconds"].includes(key)) {
      if (!Number.isInteger(value) || value < 1 || value > 3600) {
        throw new TypeError(`${key} phải là số nguyên từ 1 đến 3600 giây.`);
      }
    }
  }
}

function patchMockSettings(patch) {
  validatePatch(patch);
  if (patch.expected_version !== mockSettings.settings_version) {
    throw new ApiError("Cấu hình đã được cập nhật ở nơi khác. Hãy tải lại trước khi lưu.", {
      status: 409,
      code: "SETTINGS_VERSION_CONFLICT",
    });
  }

  const changedFields = SETTING_FIELDS.filter(
    (key) => Object.hasOwn(patch, key) && patch[key] !== mockSettings[key],
  );
  if (changedFields.length === 0) return clone(mockSettings);

  const next = {
    ...mockSettings,
    ...Object.fromEntries(changedFields.map((key) => [key, patch[key]])),
    settings_version: mockSettings.settings_version + 1,
    updated_at: new Date().toISOString(),
  };

  if (changedFields.some((key) => ["automation_mode", "temperature_threshold"].includes(key))) {
    next.gateway_sync = {
      ...mockSettings.gateway_sync,
      status: "PENDING",
      desired_gateway_version: mockSettings.settings_version + 1,
    };
  }

  mockSettings = next;
  return clone(mockSettings);
}

export const settingsService = {
  async get() {
    ensureSettingsApiEnabled();
    if (isMockApiEnabled) return clone(mockSettings);
    return assertSystemSettings(await apiClient.get(API_ENDPOINTS.settings, "getSettings"));
  },

  async patch(patch) {
    ensureSettingsApiEnabled();
    validatePatch(patch);
    if (isMockApiEnabled) return patchMockSettings(patch);
    return assertSystemSettings(
      await apiClient.patch(API_ENDPOINTS.settings, patch, "updateSettings", patch),
    );
  },
};
