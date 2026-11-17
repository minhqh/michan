import { API_ENDPOINTS } from '../api/endpoints'
import { apiClient } from '../api/client'

// Proposed history API contract. Confirm the exact paths and query parameters
// with the backend team before switching VITE_USE_MOCK_API to false.
export const historyService = {
  getSensorHistory(range = 'today') {
    const query = new URLSearchParams({ range }).toString()
    return apiClient.get(
      `${API_ENDPOINTS.sensors.history}?${query}`,
      'getSensorHistory',
      range,
    )
  },

  getSensorLogs(range = 'today') {
    const query = new URLSearchParams({ range }).toString()
    return apiClient.get(
      `${API_ENDPOINTS.sensors.logs}?${query}`,
      'getSensorLogHistory',
      range,
    )
  },
}
