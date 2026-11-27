import { API_ENDPOINTS } from "../api/endpoints";
import { apiClient, isHistoryApiEnabled } from "../api/client";

const DEFAULT_PAGE_SIZE = 100;
const DEFAULT_LOG_ORDER = "desc";
const ALLOWED_POINT_COUNTS = new Set([11, 13, 15]);
const VIETNAM_TIME_ZONE = "Asia/Ho_Chi_Minh";
const VIETNAM_UTC_OFFSET_MS = 7 * 60 * 60 * 1000;

/**
 * Resolve a UI range into the Backend's [from, to) UTC interval.
 * The "today" boundary is always midnight in Asia/Ho_Chi_Minh, regardless
 * of the browser machine's configured timezone. Rolling ranges are UTC
 * instants measured backwards from the supplied reference date.
 */
export function getHistoryWindow(range = "today", referenceDate = new Date()) {
  const to = new Date(referenceDate);
  if (Number.isNaN(to.getTime())) {
    throw new Error("Thời điểm kết thúc không hợp lệ.");
  }

  let from;
  if (range === "today") {
    const parts = new Intl.DateTimeFormat("en-CA", {
      timeZone: VIETNAM_TIME_ZONE,
      year: "numeric",
      month: "2-digit",
      day: "2-digit",
    }).formatToParts(to);
    const part = (type) => parts.find((item) => item.type === type)?.value;
    const year = Number(part("year"));
    const month = Number(part("month"));
    const day = Number(part("day"));
    if (![year, month, day].every(Number.isInteger)) {
      throw new Error("Không xác định được ngày hiện tại theo múi giờ Việt Nam.");
    }
    from = new Date(
      Date.UTC(year, month - 1, day) - VIETNAM_UTC_OFFSET_MS,
    );
  } else if (range === "24h") {
    from = new Date(to.getTime() - 24 * 60 * 60 * 1000);
  } else if (range === "7d") {
    from = new Date(to.getTime() - 7 * 24 * 60 * 60 * 1000);
  } else {
    throw new Error("Khoảng thời gian lịch sử không được hỗ trợ.");
  }

  if (
    from >= to ||
    to.getTime() - from.getTime() > 7 * 24 * 60 * 60 * 1000
  ) {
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
    query: response.query,
    items: response.items,
    nextContinuation: response.next_continuation,
    mockChart: null,
  };
}

function validateChartResponse(response, { sensorId, pointCount }) {
  if (
    !response ||
    typeof response !== "object" ||
    !response.query ||
    typeof response.query !== "object" ||
    response.query.sensor_id !== sensorId ||
    !Array.isArray(response.series) ||
    response.series.length === 0
  ) {
    throw new Error("Backend trả về ChartResponse không đúng contract v1.0.0.");
  }

  if (
    response.query.point_count !== pointCount ||
    typeof response.query.from !== "string" ||
    typeof response.query.to !== "string"
  ) {
    throw new Error("ChartResponse không khớp khoảng thời gian hoặc point_count đã yêu cầu.");
  }

  for (const series of response.series) {
    if (!Array.isArray(series.points) || series.points.length !== pointCount) {
      throw new Error("Số điểm biểu đồ Backend trả về không khớp point_count.");
    }
    for (const point of series.points) {
      if (
        !point ||
        typeof point.bucket_at !== "string" ||
        !["VALID", "NO_DATA"].includes(point.quality) ||
        !Number.isInteger(point.sample_count)
      ) {
        throw new Error("Một điểm trong ChartResponse không đúng contract.");
      }
      if (point.quality === "VALID") {
        if (
          typeof point.measured_at !== "string" ||
          typeof point.value !== "number" ||
          point.sample_count < 1
        ) {
          throw new Error("Điểm VALID trong ChartResponse thiếu số đo hợp lệ.");
        }
      } else if (
        point.measured_at !== null ||
        point.value !== null ||
        point.sample_count !== 0
      ) {
        throw new Error("Điểm NO_DATA phải có value/measured_at null và sample_count bằng 0.");
      }
    }
  }

  return {
    source: "backend",
    query: response.query,
    series: response.series,
  };
}

function buildInitialLogQuery({ range, sensorId, pageSize, window }) {
  const { from, to } = window || getHistoryWindow(range);
  const params = new URLSearchParams();
  params.set("from", from);
  params.set("to", to);
  params.set("page_size", String(pageSize));
  params.set("order", DEFAULT_LOG_ORDER);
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
  async getFirstPage({
    range = "today",
    sensorId = "",
    pageSize = DEFAULT_PAGE_SIZE,
    window = null,
    signal,
  } = {}) {
    if (!isHistoryApiEnabled) return getMockHistoryPage(range);

    const query = buildInitialLogQuery({ range, sensorId, pageSize, window });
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

  async getChart({
    sensorId,
    window,
    pointCount = 13,
    signal,
  } = {}) {
    if (!isHistoryApiEnabled) {
      throw new Error("Chart API chỉ khả dụng khi tích hợp History Backend được bật.");
    }
    if (!sensorId || typeof sensorId !== "string") {
      throw new Error("Thiếu sensor_id cho yêu cầu biểu đồ.");
    }
    if (!window?.from || !window?.to) {
      throw new Error("Thiếu khoảng thời gian cho yêu cầu biểu đồ.");
    }
    if (!ALLOWED_POINT_COUNTS.has(pointCount)) {
      throw new Error("point_count chỉ được phép là 11, 13 hoặc 15.");
    }

    const params = new URLSearchParams({
      from: window.from,
      to: window.to,
      sensor_id: sensorId,
      point_count: String(pointCount),
    });
    const response = await apiClient.request(
      `${API_ENDPOINTS.sensors.backendChart}?${params.toString()}`,
      { method: "GET", signal },
    );
    return validateChartResponse(response, { sensorId, pointCount });
  },
};
