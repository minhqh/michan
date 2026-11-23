import { API_ENDPOINTS } from "../api/endpoints";
import { apiClient, isHistoryApiEnabled } from "../api/client";

const DEFAULT_PAGE_SIZE = 100;

/**
 * Resolve a UI range into the Backend's [from, to) UTC interval.
 * `today` starts at local midnight; the other ranges are rolling windows.
 */
export function getHistoryWindow(range = "today", referenceDate = new Date()) {
  const to = new Date(referenceDate);
  if (Number.isNaN(to.getTime())) {
    throw new Error("Thời điểm kết thúc không hợp lệ.");
  }

  const from = new Date(to);
  if (range === "today") {
    from.setHours(0, 0, 0, 0);
  } else if (range === "24h") {
    from.setTime(to.getTime() - 24 * 60 * 60 * 1000);
  } else if (range === "7d") {
    from.setTime(to.getTime() - 7 * 24 * 60 * 60 * 1000);
  } else {
    throw new Error("Khoảng thời gian lịch sử không được hỗ trợ.");
  }

  if (from >= to || to.getTime() - from.getTime() > 7 * 24 * 60 * 60 * 1000) {
    throw new Error("Khoảng thời gian phải lớn hơn 0 và không vượt quá 7 ngày.");
  }

  return { from: from.toISOString(), to: to.toISOString() };
}

function validateBackendPage(response) {
  if (
    !response ||
    typeof response !== "object" ||
    !response.query ||
    typeof response.query !== "object" ||
    !Array.isArray(response.items) ||
    !Object.prototype.hasOwnProperty.call(response, "next_continuation")
  ) {
    throw new Error("Backend trả về SensorLogsResponse không đúng contract v1.0.0.");
  }

  if (
    response.next_continuation !== null &&
    typeof response.next_continuation !== "string"
  ) {
    throw new Error("Backend trả về continuation không hợp lệ.");
  }

  return {
    source: "backend",
    query: response.query || null,
    items: response.items,
    nextContinuation: response.next_continuation,
    mockChart: null,
  };
}

function buildInitialQuery({ range, sensorId, pageSize, window }) {
  const { from, to } = window || getHistoryWindow(range);
  const params = new URLSearchParams();
  params.set("from", from);
  params.set("to", to);
  params.set("page_size", String(pageSize));
  if (sensorId) params.set("sensor_id", sensorId);
  return params.toString();
}

async function getMockHistoryPage(range) {
  const [chartResult, logsResult] = await Promise.all([
    apiClient.get(
      `${API_ENDPOINTS.sensors.history}?${new URLSearchParams({ range })}`,
      "getSensorHistory",
      range,
    ),
    apiClient.get(
      `${API_ENDPOINTS.sensors.logs}?${new URLSearchParams({ range })}`,
      "getSensorLogHistory",
      range,
    ),
  ]);

  if (chartResult?.success === false || logsResult?.success === false) {
    throw new Error(
      chartResult?.error?.message ||
        logsResult?.error?.message ||
        "Không thể tải lịch sử cảm biến Mock.",
    );
  }
  if (!Array.isArray(chartResult?.data) || !Array.isArray(logsResult?.data)) {
    throw new Error("Dữ liệu lịch sử Mock trả về không đúng định dạng.");
  }

  return {
    source: "mock",
    query: null,
    items: logsResult.data,
    nextContinuation: null,
    mockChart: chartResult.data,
  };
}

export const historyService = {
  async getFirstPage({ range = "today", sensorId = "", pageSize = DEFAULT_PAGE_SIZE, window = null, signal } = {}) {
    if (!isHistoryApiEnabled) return getMockHistoryPage(range);

    const query = buildInitialQuery({ range, sensorId, pageSize, window });
    const response = await apiClient.request(
      `${API_ENDPOINTS.sensors.backendLogs}?${query}`,
      { method: "GET", signal },
    );
    return validateBackendPage(response);
  },

  async getNextPage({ continuation, signal } = {}) {
    if (!isHistoryApiEnabled) {
      return {
        source: "mock",
        query: null,
        items: [],
        nextContinuation: null,
        mockChart: null,
      };
    }
    if (typeof continuation !== "string" || !continuation) {
      throw new Error("Không có continuation hợp lệ để tải trang tiếp theo.");
    }

    // Backend contract: a cursor follow-up contains ONLY continuation.
    const query = new URLSearchParams({ continuation }).toString();
    const response = await apiClient.request(
      `${API_ENDPOINTS.sensors.backendLogs}?${query}`,
      { method: "GET", signal },
    );
    return validateBackendPage(response);
  },
};
