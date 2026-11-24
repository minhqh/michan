import { AUTH_ENDPOINTS } from "../api/authEndpoints";
import { apiClient, clearAccessToken, setAccessToken } from "../api/client";

export const authService = {
  async login({ username, password }) {
    const result = await apiClient.request(AUTH_ENDPOINTS.login, {
      method: "POST",
      auth: false,
      body: { username, password },
    });

    if (!result?.access_token || !result?.user) {
      throw new Error("Backend trả về dữ liệu đăng nhập không hợp lệ.");
    }

    setAccessToken(result.access_token);
    return result.user;
  },

  getCurrentUser() {
    return apiClient.request(AUTH_ENDPOINTS.me);
  },

  async logout() {
    try {
      await apiClient.request(AUTH_ENDPOINTS.logout, { method: "POST" });
    } finally {
      clearAccessToken();
    }
  },
};
