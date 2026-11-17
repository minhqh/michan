import { API_ENDPOINTS } from '../api/endpoints'
import { apiClient } from '../api/client'

export const voiceService = {
  processCommand(text) {
    return apiClient.post(API_ENDPOINTS.voice, { text }, 'processVoiceCommand', text)
  },
}
