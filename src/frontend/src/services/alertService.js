import { API_ENDPOINTS } from '../api/endpoints'
import { apiClient } from '../api/client'

// This feature remains Mock-only until the Alerts integration phase.
export const alertService = {
  getAll({ status = 'all' } = {}) {
    const query = new URLSearchParams({ status }).toString()
    return apiClient.get(`${API_ENDPOINTS.alerts}?${query}`, 'getAlerts', { status })
  },

  acknowledge(alertId) {
    return apiClient.post(
      API_ENDPOINTS.acknowledgeAlert(alertId),
      {},
      'acknowledgeAlert',
      alertId,
    )
  },
}
