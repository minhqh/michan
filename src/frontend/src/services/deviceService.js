import { API_ENDPOINTS } from '../api/endpoints'
import { apiClient } from '../api/client'

export const deviceService = {
  getAll() {
    return apiClient.get(API_ENDPOINTS.devices.list, 'getDevices')
  },
  getById(deviceId) {
    return apiClient.get(API_ENDPOINTS.devices.detail(deviceId), 'getDevice', deviceId)
  },
  sendCommand(deviceId, action, source = 'manual') {
    return apiClient.post(API_ENDPOINTS.devices.command(deviceId), { action, source }, 'sendDeviceCommand', deviceId, action, source)
  },
}
