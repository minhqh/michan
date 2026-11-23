import { API_ENDPOINTS } from "../api/endpoints";
import { apiClient, isDeviceCommandsApiEnabled } from "../api/client";

export const deviceService = {
  // Legacy Mock adapters stay intact for Dashboard Mock and the not-yet-integrated
  // Alerts module. Phase 4 uses getBackendSnapshot() explicitly.
  getAll() {
    return apiClient.get(API_ENDPOINTS.devices.list, "getDevices");
  },

  getById(deviceId) {
    return apiClient.get(
      API_ENDPOINTS.devices.detail(deviceId),
      "getDevice",
      deviceId,
    );
  },

  sendCommand(deviceId, action, source = "manual") {
    return apiClient.post(
      API_ENDPOINTS.devices.command(deviceId),
      { action, source },
      "sendDeviceCommand",
      deviceId,
      action,
      source,
    );
  },

  async getBackendDevices({ signal } = {}) {
    if (!isDeviceCommandsApiEnabled) {
      throw new Error("Devices & Commands Backend API chưa được bật.");
    }

    const response = await apiClient.request(API_ENDPOINTS.dashboard.devices, {
      method: "GET",
      signal,
    });
    if (!Array.isArray(response?.items)) {
      throw new Error("Backend trả về catalog thiết bị không đúng contract v1.0.0.");
    }
    return response.items;
  },

  async getBackendGateways({ signal } = {}) {
    if (!isDeviceCommandsApiEnabled) {
      throw new Error("Devices & Commands Backend API chưa được bật.");
    }

    const response = await apiClient.request(API_ENDPOINTS.dashboard.gateways, {
      method: "GET",
      signal,
    });
    if (!Array.isArray(response?.items)) {
      throw new Error("Backend trả về catalog Gateway không đúng contract v1.0.0.");
    }
    return response.items;
  },

  async getBackendSnapshot({ signal } = {}) {
    const [devices, gateways] = await Promise.all([
      this.getBackendDevices({ signal }),
      this.getBackendGateways({ signal }),
    ]);

    return { devices, gateways };
  },
};
