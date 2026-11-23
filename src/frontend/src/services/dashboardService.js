import { apiClient, isDashboardApiEnabled } from "../api/client";
import { API_ENDPOINTS } from "../api/endpoints";
import { sensorService } from "./sensorService";
import { deviceService } from "./deviceService";

function unwrapMockResult(result, label) {
  if (result?.success === false) {
    throw new Error(result.error?.message || `Không thể tải ${label}.`);
  }
  return result?.data;
}

export const dashboardService = {
  async getSnapshot() {
    if (isDashboardApiEnabled) {
      const [gatewaysResponse, devicesResponse, sensorsResponse] =
        await Promise.all([
          apiClient.get(API_ENDPOINTS.dashboard.gateways),
          apiClient.get(API_ENDPOINTS.dashboard.devices),
          apiClient.get(API_ENDPOINTS.dashboard.latestSensors),
        ]);

      if (
        !Array.isArray(gatewaysResponse?.items) ||
        !Array.isArray(devicesResponse?.items) ||
        !Array.isArray(sensorsResponse?.items)
      ) {
        throw new Error("Backend trả về Dashboard DTO không đúng contract v1.0.0.");
      }

      return {
        source: "backend",
        fetchedAt: new Date().toISOString(),
        evaluatedAt: sensorsResponse.evaluated_at,
        maxSensorAgeSeconds: sensorsResponse.max_sensor_age_seconds,
        gateways: gatewaysResponse.items,
        devices: devicesResponse.items,
        latestSensors: sensorsResponse.items,
        mockSensors: null,
        mockHistory: [],
      };
    }

    // Keep the legacy in-memory Mock API available for demo mode and for
    // modules that have not reached their integration phase yet.
    const [sensorResult, historyResult, deviceResult] = await Promise.all([
      sensorService.getCurrent(),
      sensorService.getHistory("today"),
      deviceService.getAll(),
    ]);

    return {
      source: "mock",
      fetchedAt: new Date().toISOString(),
      evaluatedAt: null,
      maxSensorAgeSeconds: null,
      gateways: [],
      devices: unwrapMockResult(deviceResult, "danh sách thiết bị") || [],
      latestSensors: [],
      mockSensors: unwrapMockResult(sensorResult, "số đo cảm biến") || null,
      mockHistory: unwrapMockResult(historyResult, "lịch sử cảm biến") || [],
    };
  },
};
