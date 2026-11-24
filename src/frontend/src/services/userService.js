import { API_ENDPOINTS } from "../api/endpoints";
import { apiClient } from "../api/client";

const DEFAULT_LIMIT = 20;

export const userService = {
  async list({ limit = DEFAULT_LIMIT, offset = 0 } = {}) {
    const query = new URLSearchParams({
      limit: String(limit),
      offset: String(offset),
    });
    const result = await apiClient.request(
      `${API_ENDPOINTS.users}?${query.toString()}`,
      { method: "GET" },
    );

    if (
      !result ||
      !Array.isArray(result.items) ||
      !Number.isInteger(result.total) ||
      !Number.isInteger(result.limit) ||
      !Number.isInteger(result.offset)
    ) {
      throw new Error("Backend trả về danh sách tài khoản không hợp lệ.");
    }

    return result;
  },

  async create({ username, password, role }) {
    const result = await apiClient.request(API_ENDPOINTS.users, {
      method: "POST",
      body: { username, password, role },
    });
    return result;
  },

  async changeRole(userId, role) {
    return apiClient.request(API_ENDPOINTS.userRole(userId), {
      method: "PATCH",
      body: { role },
    });
  },
};
