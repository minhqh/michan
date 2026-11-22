import { API_ENDPOINTS } from '../api/endpoints'
import { apiClient } from '../api/client'

// Proposed Command Log contract. Query parameters and response shape must be
// agreed with the Backend team before using the real API.
export const commandHistoryService = {
  getAll(filters = {}) {
    const query = new URLSearchParams(
      Object.entries(filters).filter(([, value]) => value && value !== 'all'),
    ).toString()
    const path = query
      ? `${API_ENDPOINTS.commandHistory}?${query}`
      : API_ENDPOINTS.commandHistory

    return apiClient.get(path, 'getCommandHistory', filters)
  },
}
