import { API_ENDPOINTS } from '../api/endpoints'
import { apiClient } from '../api/client'

export const sensorService = {
  getCurrent() {
    return apiClient.get(API_ENDPOINTS.sensors.current, 'getCurrentSensors')
  },
  getHistory(range = 'today') {
    const query = new URLSearchParams({ range }).toString()
    return apiClient.get(`${API_ENDPOINTS.sensors.history}?${query}`, 'getSensorHistory')
  },
}
