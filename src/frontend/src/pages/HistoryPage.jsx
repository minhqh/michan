import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { ExportIcon } from "../components/icons/Icons";
import { isHistoryApiEnabled } from "../api/client";
import { historyService } from "../services/historyService";
import {
  LineChart,
  Line,
  XAxis,
  YAxis,
  CartesianGrid,
  Tooltip,
  Legend,
  ResponsiveContainer,
} from "recharts";

const ranges = [
  { label: "Hôm nay", value: "today" },
  { label: "24 giờ", value: "24h" },
  { label: "7 ngày", value: "7d" },
];

const PAGE_SIZES = [50, 100, 250, 500, 1000];
const QUANTITY_KEYS = ["temperature", "humidity", "light", "door_open"];
function formatValue(value) {
  return value === null || value === undefined || value === "" ? "—" : value;
}

function formatDateTime(value) {
  if (!value) return "—";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return String(value);
  return new Intl.DateTimeFormat("vi-VN", {
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
    hour12: false,
  }).format(date);
}

function formatChartAxisTime(value, range) {
  const timestamp = Number(value);
  const date = new Date(timestamp);
  if (!Number.isFinite(timestamp) || Number.isNaN(date.getTime())) return "—";

  const options = {
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
  };

  // Rolling windows cross a date boundary, so include the date on their ticks.
  if (range !== "today") {
    options.day = "2-digit";
    options.month = "2-digit";
  }

  return new Intl.DateTimeFormat("vi-VN", options).format(date);
}

function getBackendChartWindow(query, range) {
  const start = Date.parse(query?.from || "");
  const end = Date.parse(query?.to || "");
  if (!Number.isFinite(start) || !Number.isFinite(end) || end <= start)
    return null;

  // Today: 10 equal divisions. A rolling day: 2-hour divisions.
  // Seven days: 12-hour divisions (14 divisions across the full week).
  const divisions = range === "7d" ? 14 : range === "24h" ? 12 : 10;
  const duration = end - start;
  const ticks = Array.from({ length: divisions + 1 }, (_, index) =>
    Math.round(start + (duration * index) / divisions),
  );

  return { domain: [start, end], ticks };
}

function getSensorLabel(sensorId) {
  const labels = {
    "dht-01": "DHT11",
    "ldr-01": "LDR",
    "reed-01": "REED",
  };
  return labels[sensorId] || sensorId || "Không xác định";
}

function getUnitLabel(unit) {
  if (unit === "Cel") return "°C";
  if (unit === "%") return "%";
  if (unit === "raw") return "raw";
  if (unit === "state") return "state";
  return unit || "";
}

function getQuantityValue(quantity) {
  if (
    quantity?.quality !== "VALID" ||
    quantity.value === null ||
    quantity.value === undefined ||
    !Number.isFinite(quantity.value)
  ) {
    return null;
  }
  return quantity.value;
}

function getQualityStyle(quality) {
  if (quality === "VALID")
    return "bg-emerald-500/15 text-emerald-300 border-emerald-400/20";
  if (quality === "PARTIAL" || quality === "MISSING")
    return "bg-amber-500/15 text-amber-300 border-amber-400/20";
  if (quality === "INVALID" || quality === "ALL_INVALID")
    return "bg-rose-500/15 text-rose-300 border-rose-400/20";
  return "bg-slate-500/15 text-slate-300 border-slate-400/20";
}

function getErrorMessage(error) {
  const message =
    error?.detail || error?.message || "Không thể tải lịch sử cảm biến.";
  const parts = [message];
  if (error?.code) parts.push(`Mã lỗi: ${error.code}`);
  if (error?.requestId) parts.push(`Request ID: ${error.requestId}`);
  if (error?.retryAfter) parts.push(`Thử lại sau ${error.retryAfter} giây.`);
  return parts.join(" · ");
}

function getEventKey(event) {
  return `${event?.gateway_id || "gateway"}:${event?.event_id || "event"}`;
}

/**
 * Resolve the selected UI range into the Backend's [from, to) UTC interval.
 * "today" starts at local midnight; rolling ranges are measured backwards
 * from the time the user selects or refreshes the range.
 */
function getHistoryWindow(range = "today", referenceDate = new Date()) {
  const to = new Date(referenceDate);
  if (Number.isNaN(to.getTime())) {
    throw new Error("Thời điểm kết thúc khoảng lịch sử không hợp lệ.");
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

function escapeCsv(value) {
  return `"${String(value ?? "").replaceAll('"', '""')}"`;
}

function buildBackendCsv(items) {
  const headers = [
    "gateway_id",
    "event_id",
    "sensor_id",
    "measured_at",
    "received_at",
    "is_replay",
    "quality_summary",
    ...QUANTITY_KEYS.flatMap((key) => [
      `${key}_value`,
      `${key}_unit`,
      `${key}_quality`,
      `${key}_reason`,
    ]),
  ];

  const rows = items.map((event) => [
    event.gateway_id,
    event.event_id,
    event.sensor_id,
    event.measured_at,
    event.received_at,
    event.is_replay,
    event.quality_summary,
    ...QUANTITY_KEYS.flatMap((key) => {
      const quantity = event.quantities?.[key] || {};
      return [quantity.value, quantity.unit, quantity.quality, quantity.reason];
    }),
  ]);

  return [headers, ...rows]
    .map((row) => row.map(escapeCsv).join(","))
    .join("\r\n");
}

function buildMockCsv(items) {
  const headers = [
    "Timestamp",
    "Temperature (°C)",
    "Humidity (%)",
    "Light (raw)",
    "Status",
  ];
  const rows = items.map((row) => [
    row.ts,
    row.temp,
    row.hum,
    row.light,
    row.status,
  ]);
  return [headers, ...rows]
    .map((row) => row.map(escapeCsv).join(","))
    .join("\r\n");
}

function QuantityCell({ quantity, fallbackUnit }) {
  const value = getQuantityValue(quantity);
  const unit = getUnitLabel(quantity?.unit || fallbackUnit);
  const quality = quantity?.quality || "UNKNOWN";
  return (
    <div className="min-w-24 space-y-1">
      <div className="font-medium text-slate-100">
        {formatValue(value)}
        {value !== null && unit ? ` ${unit}` : ""}
      </div>
      <span
        className={`inline-flex rounded-full border px-1.5 py-0.5 text-[9px] font-semibold ${getQualityStyle(quality)}`}
      >
        {quality}
      </span>
      {quantity?.reason && (
        <div className="text-[9px] text-amber-300" title={quantity.reason}>
          {quantity.reason}
        </div>
      )}
    </div>
  );
}

function BackendHistoryTable({ items }) {
  if (items.length === 0) {
    return (
      <div className="px-4 py-10 text-center text-sm text-slate-400">
        Không có event cảm biến trong khoảng thời gian đã chọn.
      </div>
    );
  }

  return (
    <div className="overflow-x-auto">
      <table className="w-full min-w-[1250px] text-sm">
        <thead>
          <tr className="border-b border-white/5 text-left">
            {[
              "Sensor / Event",
              "Đo lúc",
              "Backend nhận",
              "Nhiệt độ",
              "Độ ẩm",
              "Ánh sáng",
              "Cửa",
              "Chất lượng",
              "Loại dữ liệu",
            ].map((heading) => (
              <th
                key={heading}
                className="px-4 py-3 text-[10px] font-semibold uppercase tracking-wider text-slate-500"
              >
                {heading}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {items.map((event) => (
            <tr
              key={getEventKey(event)}
              className="border-b border-white/5 last:border-0 align-top hover:bg-white/[0.03]"
            >
              <td className="px-4 py-3">
                <div className="font-semibold text-slate-200">
                  {getSensorLabel(event.sensor_id)}
                </div>
                <div className="mt-1 text-[10px] text-slate-500">
                  {event.sensor_id}
                </div>
                <div
                  className="mt-1 max-w-44 truncate font-mono text-[9px] text-slate-600"
                  title={event.event_id}
                >
                  {event.event_id}
                </div>
              </td>
              <td className="whitespace-nowrap px-4 py-3 font-mono text-[10px] text-slate-400">
                {formatDateTime(event.measured_at)}
              </td>
              <td className="whitespace-nowrap px-4 py-3 font-mono text-[10px] text-slate-400">
                {formatDateTime(event.received_at)}
              </td>
              <td className="px-4 py-3">
                <QuantityCell quantity={event.quantities?.temperature} />
              </td>
              <td className="px-4 py-3">
                <QuantityCell quantity={event.quantities?.humidity} />
              </td>
              <td className="px-4 py-3">
                <QuantityCell quantity={event.quantities?.light} />
              </td>
              <td className="px-4 py-3">
                <QuantityCell quantity={event.quantities?.door_open} />
              </td>
              <td className="px-4 py-3">
                <span
                  className={`inline-flex rounded-full border px-2 py-1 text-[10px] font-bold ${getQualityStyle(event.quality_summary)}`}
                >
                  {event.quality_summary}
                </span>
              </td>
              <td className="px-4 py-3">
                {event.is_replay ? (
                  <span className="rounded-full border border-amber-400/20 bg-amber-500/10 px-2 py-1 text-[10px] text-amber-300">
                    Gửi bù
                  </span>
                ) : (
                  <span className="rounded-full border border-cyan-400/20 bg-cyan-500/10 px-2 py-1 text-[10px] text-cyan-300">
                    Trực tiếp
                  </span>
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function MockHistoryTable({ items }) {
  if (items.length === 0) {
    return (
      <div className="px-4 py-10 text-center text-sm text-slate-400">
        Chưa có dữ liệu lịch sử Mock.
      </div>
    );
  }
  return (
    <div className="overflow-x-auto">
      <table className="w-full min-w-[700px] text-sm">
        <thead>
          <tr className="border-b border-white/5 text-left">
            {[
              "Timestamp",
              "Temp (°C)",
              "Humidity (%)",
              "Light (raw)",
              "Status",
            ].map((heading) => (
              <th
                key={heading}
                className="px-4 py-3 text-[10px] font-semibold uppercase tracking-wider text-slate-500"
              >
                {heading}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {items.map((row, index) => (
            <tr
              key={`${row.ts || "mock"}-${index}`}
              className="border-b border-white/5 last:border-0 hover:bg-white/[0.03]"
            >
              <td className="whitespace-nowrap px-4 py-3 font-mono text-[11px] text-slate-400">
                {formatValue(row.ts)}
              </td>
              <td className="px-4 py-3 font-medium text-orange-400">
                {formatValue(row.temp)}
              </td>
              <td className="px-4 py-3 font-medium text-cyan-400">
                {formatValue(row.hum)}
              </td>
              <td className="px-4 py-3 font-medium text-yellow-400">
                {formatValue(row.light)}
              </td>
              <td className="px-4 py-3 text-slate-300">
                {formatValue(row.status)}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

const CHART_FETCH_PAGE_SIZE = 1000;
// Scan every cursor page to cover the complete selected interval. Pace requests
// below the Backend's shared rolling read budget instead of truncating at 3 pages.
const CHART_PAGE_REQUEST_GAP_MS = 1800;
const HISTORY_AUTO_REFRESH_INTERVAL_MS = 30_000;
const CHART_SAMPLE_DIVISIONS = { today: 10, "24h": 12, "7d": 14 };

function appendUniqueEvents(currentItems, incomingItems) {
  const seen = new Set(currentItems.map(getEventKey));
  const additions = [];
  for (const event of incomingItems) {
    const key = getEventKey(event);
    if (!seen.has(key)) {
      seen.add(key);
      additions.push(event);
    }
  }
  return [...currentItems, ...additions];
}

function buildBackendChartData(items, range, window) {
  const start = Date.parse(window?.from || "");
  const end = Date.parse(window?.to || "");
  const divisions = CHART_SAMPLE_DIVISIONS[range] || 10;
  if (!Number.isFinite(start) || !Number.isFinite(end) || end <= start)
    return [];

  const events = items
    .filter((event) => {
      const temperature = event?.quantities?.temperature;
      const humidity = event?.quantities?.humidity;
      return temperature?.unit === "Cel" || humidity?.unit === "%";
    })
    .map((event) => {
      const timestamp = Date.parse(event?.measured_at || "");
      if (!Number.isFinite(timestamp) || timestamp < start || timestamp >= end)
        return null;
      return {
        timestamp,
        measuredAt: event.measured_at,
        eventId: event.event_id,
        temp: getQuantityValue(event.quantities?.temperature),
        hum: getQuantityValue(event.quantities?.humidity),
      };
    })
    .filter(Boolean)
    .filter((event) => event.temp !== null || event.hum !== null)
    .sort((left, right) => left.timestamp - right.timestamp);

  // Ten divisions need eleven endpoints. Select the real event nearest to
  // each evenly spaced target timestamp. Midpoint boundaries make the
  // candidate windows disjoint, so one event cannot represent two endpoints.
  // If a window has no event, keep an explicit null gap instead of inventing
  // or interpolating a sensor value.
  const sampled = [];
  let eventIndex = 0;
  const duration = end - start;

  for (let index = 0; index <= divisions; index += 1) {
    const target = start + (duration * index) / divisions;
    const bucketStart =
      index === 0
        ? start
        : start + (duration * (index - 0.5)) / divisions;
    const bucketEnd =
      index === divisions
        ? end
        : start + (duration * (index + 0.5)) / divisions;

    while (
      eventIndex < events.length &&
      events[eventIndex].timestamp < bucketStart
    ) {
      eventIndex += 1;
    }

    let representative = null;
    let nearestDistance = Number.POSITIVE_INFINITY;
    let scanIndex = eventIndex;

    while (
      scanIndex < events.length &&
      events[scanIndex].timestamp < bucketEnd
    ) {
      const candidate = events[scanIndex];
      const distance = Math.abs(candidate.timestamp - target);
      if (distance < nearestDistance) {
        representative = candidate;
        nearestDistance = distance;
      }
      scanIndex += 1;
    }

    sampled.push(
      representative
        ? {
            // The chart node is aligned to the evenly spaced timeline marker.
            // The tooltip separately identifies the real source measurement.
            timestamp: Math.round(target),
            measuredAt: representative.measuredAt,
            eventId: representative.eventId,
            temp: representative.temp,
            hum: representative.hum,
            isGap: false,
          }
        : {
            timestamp: Math.round(target),
            measuredAt: null,
            eventId: null,
            temp: null,
            hum: null,
            isGap: true,
          },
    );

    // Advance past this disjoint candidate window. Events at bucketEnd are
    // considered by the next window because its lower bound is inclusive.
    eventIndex = scanIndex;
  }

  return sampled;
}

function BackendChartTooltip({ active, payload, label }) {
  if (!active || !Array.isArray(payload) || payload.length === 0) return null;
  const sample = payload[0]?.payload || {};
  const temp = sample.temp;
  const hum = sample.hum;

  return (
    <div className="rounded-lg border border-white/10 bg-[#0f1629] px-3 py-2 text-xs shadow-xl">
      <p className="font-semibold text-slate-100">Mốc thời gian</p>
      <p className="mt-0.5 text-slate-300">{formatDateTime(Number(label))}</p>
      {sample.measuredAt && (
        <p className="mt-1 text-[10px] text-slate-500">
          Số đo thực tế gần nhất: {formatDateTime(sample.measuredAt)}
        </p>
      )}
      {sample.eventId && (
        <p className="mt-0.5 max-w-56 truncate font-mono text-[9px] text-slate-600" title={sample.eventId}>
          Event: {sample.eventId}
        </p>
      )}
      <div className="mt-2 space-y-1">
        <p className="text-orange-400">Nhiệt độ: {temp ?? "—"}{temp !== null ? " °C" : ""}</p>
        <p className="text-cyan-400">Độ ẩm: {hum ?? "—"}{hum !== null ? " %" : ""}</p>
      </div>
    </div>
  );
}

export default function HistoryPage() {
  const [range, setRange] = useState("today");
  const [rangeWindow, setRangeWindow] = useState(() => getHistoryWindow("today"));
  const [sensorId, setSensorId] = useState("");

  // The log table and chart deliberately own independent page sizes, items,
  // continuation cursors and loading/error states.
  const [tablePageSize, setTablePageSize] = useState(100);
  const [tableItems, setTableItems] = useState([]);
  const [tableMockChart, setTableMockChart] = useState([]);
  const [tableQuery, setTableQuery] = useState(null);
  const [tableNextContinuation, setTableNextContinuation] = useState(null);
  const [tableLoading, setTableLoading] = useState(true);
  const [tableLoadingMore, setTableLoadingMore] = useState(false);
  const [tableError, setTableError] = useState("");
  const [tableLoadMoreError, setTableLoadMoreError] = useState("");

  const [chartItems, setChartItems] = useState([]);
  const [chartQuery, setChartQuery] = useState(null);
  const [chartNextContinuation, setChartNextContinuation] = useState(null);
  const [chartLoading, setChartLoading] = useState(isHistoryApiEnabled);
  const [chartLoadingMore, setChartLoadingMore] = useState(false);
  const [chartError, setChartError] = useState("");
  const [chartLoadMoreError, setChartLoadMoreError] = useState("");
  const [chartPagesLoaded, setChartPagesLoaded] = useState(0);

  const [source, setSource] = useState(
    isHistoryApiEnabled ? "backend" : "mock",
  );
  const [knownSensorIds, setKnownSensorIds] = useState([]);
  const [refreshKey, setRefreshKey] = useState(0);
  const [historyRetryWaitSeconds, setHistoryRetryWaitSeconds] = useState(0);
  const [lastRefreshedAt, setLastRefreshedAt] = useState(null);
  const rateLimitUntilRef = useRef(0);
  const manualResumeRequiredRef = useRef(false);
  const pageBusyRef = useRef(true);
  const chartItemsRef = useRef(chartItems);
  chartItemsRef.current = chartItems;
  const preserveTableDataRef = useRef(false);
  const selectionRef = useRef({ range, sensorId });
  selectionRef.current = { range, sensorId };
  pageBusyRef.current = tableLoading || tableLoadingMore || chartLoading || chartLoadingMore;

  // Countdown is presentation only. When it reaches zero, no request is sent
  // automatically; the user chooses when to retry, as required by API v1.0.0.
  useEffect(() => {
    if (historyRetryWaitSeconds <= 0) return undefined;
    const timer = window.setTimeout(() => {
      setHistoryRetryWaitSeconds((current) => Math.max(0, current - 1));
    }, 1000);
    return () => window.clearTimeout(timer);
  }, [historyRetryWaitSeconds]);


  const registerRateLimit = useCallback((error) => {
    if (error?.status !== 429 && error?.code !== "RATE_LIMITED") return 0;

    const retryAfter = Number(error?.retryAfter);
    // Retry-After is mandatory in Backend v1.0.0. Use a conservative fallback
    // only if a proxy stripped the header, and never replay the blocked request.
    const waitSeconds =
      Number.isFinite(retryAfter) && retryAfter > 0
        ? Math.ceil(retryAfter)
        : 60;
    const until = Date.now() + waitSeconds * 1000;
    rateLimitUntilRef.current = Math.max(rateLimitUntilRef.current, until);
    manualResumeRequiredRef.current = true;
    setHistoryRetryWaitSeconds(
      Math.max(1, Math.ceil((rateLimitUntilRef.current - Date.now()) / 1000)),
    );
    return waitSeconds;
  }, []);

  const waitBeforeChartPage = useCallback(async (signal) => {
    await new Promise((resolve) =>
      window.setTimeout(resolve, CHART_PAGE_REQUEST_GAP_MS),
    );
    return !signal?.aborted;
  }, []);

  // Log table: first page is intentionally independent from chart history.
  useEffect(() => {
    const controller = new AbortController();

    historyService
      .getFirstPage({
        range,
        sensorId,
        pageSize: tablePageSize,
        window: rangeWindow,
        signal: controller.signal,
      })
      .then((result) => {
        if (controller.signal.aborted) return;
        if (!Array.isArray(result?.items)) {
          throw new Error("Dữ liệu Sensor Logs không đúng định dạng.");
        }

        setTableItems((current) => {
          const nextItems = preserveTableDataRef.current
            ? appendUniqueEvents(current, result.items)
            : result.items;
          preserveTableDataRef.current = false;
          return nextItems;
        });
        setTableMockChart(result.mockChart || []);
        setSource(result.source);
        setTableQuery(result.query);
        setTableNextContinuation(result.nextContinuation);
        setKnownSensorIds((current) =>
          [
            ...new Set([
              ...current,
              ...result.items.map((event) => event.sensor_id).filter(Boolean),
            ]),
          ].sort(),
        );
        setTableError("");
        setTableLoadMoreError("");
        setLastRefreshedAt(new Date());
      })
      .catch((loadError) => {
        if (controller.signal.aborted) return;
        registerRateLimit(loadError);
        manualResumeRequiredRef.current = true;
        setTableError(getErrorMessage(loadError));
      })
      .finally(() => {
        if (!controller.signal.aborted) setTableLoading(false);
      });

    return () => controller.abort();
  }, [
    range,
    sensorId,
    tablePageSize,
    refreshKey,
    rangeWindow.from,
    rangeWindow.to,
    registerRateLimit,
  ]);

  // Chart: scan its own cursor stream through the end of the selected interval.
  // The page size is 1000 and cursor requests are paced to respect shared quota.
  useEffect(() => {
    if (!isHistoryApiEnabled) return undefined;

    const controller = new AbortController();
    let currentItems = [];
    const previousChartItems = chartItemsRef.current;
    const preservePreviousChartUntilComplete = previousChartItems.length > 0;
    let cursor = null;
    let pageCount = 0;
    const seenCursors = new Set();

    const loadChartPages = async () => {
      try {
        let page = await historyService.getFirstPage({
          range,
          sensorId,
          pageSize: CHART_FETCH_PAGE_SIZE,
          window: rangeWindow,
          signal: controller.signal,
        });

        if (controller.signal.aborted) return;
        if (!Array.isArray(page?.items)) {
          throw new Error("Backend trả về dữ liệu biểu đồ không hợp lệ.");
        }

        currentItems = appendUniqueEvents(currentItems, page.items);
        if (!preservePreviousChartUntilComplete) setChartItems(currentItems);
        cursor = page.nextContinuation;
        pageCount = 1;
        setChartQuery(page.query);
        setChartNextContinuation(cursor);
        setChartPagesLoaded(pageCount);

        while (cursor && !controller.signal.aborted) {
          if (seenCursors.has(cursor)) {
            throw new Error(
              "Backend lặp continuation token; đã dừng tải để tránh vòng lặp vô hạn.",
            );
          }
          seenCursors.add(cursor);
          if (!(await waitBeforeChartPage(controller.signal))) return;
          if (isHistoryRateLimited()) {
            manualResumeRequiredRef.current = true;
            break;
          }

          page = await historyService.getNextPage({
            continuation: cursor,
            signal: controller.signal,
          });
          if (controller.signal.aborted) return;
          if (!Array.isArray(page?.items)) {
            throw new Error(
              "Backend trả về trang dữ liệu biểu đồ không hợp lệ.",
            );
          }

          currentItems = appendUniqueEvents(currentItems, page.items);
          if (!preservePreviousChartUntilComplete) setChartItems(currentItems);
          cursor = page.nextContinuation;
          pageCount += 1;
          setChartNextContinuation(cursor);
          setChartPagesLoaded(pageCount);
        }
        if (!controller.signal.aborted) setChartItems(currentItems);
      } catch (loadError) {
        if (!controller.signal.aborted) {
          registerRateLimit(loadError);
          manualResumeRequiredRef.current = true;
          setChartItems(appendUniqueEvents(previousChartItems, currentItems));
          setChartError(getErrorMessage(loadError));
        }
      } finally {
        if (!controller.signal.aborted) setChartLoading(false);
      }
    };

    loadChartPages();
    return () => controller.abort();
  }, [
    range,
    sensorId,
    refreshKey,
    rangeWindow.from,
    rangeWindow.to,
    registerRateLimit,
    waitBeforeChartPage,
  ]);

  const chartData = useMemo(() => {
    if (source === "mock") {
      return tableMockChart.map((row) => ({
        label: row.time,
        temp: row.temp ?? null,
        hum: row.hum ?? null,
      }));
    }
    return buildBackendChartData(chartItems, range, chartQuery || rangeWindow);
  }, [chartItems, chartQuery, range, rangeWindow, source, tableMockChart]);

  const backendChartWindow =
    source === "backend"
      ? getBackendChartWindow(chartQuery || rangeWindow, range)
      : null;
  const shouldRenderBackendChart =
    source === "backend" && backendChartWindow !== null;
  const chartDhtEvents = useMemo(
    () =>
      chartItems.filter(
        (event) =>
          event?.quantities?.temperature?.unit === "Cel" ||
          event?.quantities?.humidity?.unit === "%",
      ),
    [chartItems],
  );
  const loadedChartCoverage = useMemo(() => {
    if (source !== "backend") return null;
    return chartDhtEvents.reduce((coverage, event) => {
      const timestamp = Date.parse(event.measured_at || "");
      if (!Number.isFinite(timestamp)) return coverage;
      return coverage
        ? {
            from: Math.min(coverage.from, timestamp),
            to: Math.max(coverage.to, timestamp),
          }
        : { from: timestamp, to: timestamp };
    }, null);
  }, [chartDhtEvents, source]);

  const chartDivisionCount = CHART_SAMPLE_DIVISIONS[range] || 10;
  const chartSampleCount = chartDivisionCount + 1;
  const chartPointCount = chartData.filter(
    (point) => point.temp !== null || point.hum !== null,
  ).length;
  const chartDhtEventCount = chartDhtEvents.length;

  const resetBothStreams = (
    nextRange,
    nextSensorId = sensorId,
    { preserveData = false } = {},
  ) => {
    const nextWindow = getHistoryWindow(nextRange);
    setRangeWindow(nextWindow);
    setRange(nextRange);
    setSensorId(nextSensorId);
    preserveTableDataRef.current = preserveData;

    if (preserveData) {
      const fromMs = Date.parse(nextWindow.from);
      const toMs = Date.parse(nextWindow.to);
      setTableItems((current) => current.filter((event) => {
        const measuredAt = Date.parse(event?.measured_at || event?.ts || "");
        return !Number.isFinite(measuredAt) || (measuredAt >= fromMs && measuredAt < toMs);
      }));
    }

    setTableLoading(true);
    setTableError("");
    setTableQuery(null);
    setTableNextContinuation(null);
    setTableLoadMoreError("");
    if (!preserveData) setTableItems([]);

    if (isHistoryApiEnabled) setChartLoading(true);
    setChartError("");
    setChartQuery(null);
    setChartNextContinuation(null);
    setChartLoadMoreError("");
    setChartPagesLoaded(0);
    if (!preserveData) setChartItems([]);
  };

  const isHistoryRateLimited = () => Date.now() < rateLimitUntilRef.current;

  const handleRangeChange = (nextRange) => {
    if (isHistoryRateLimited() || nextRange === range) return;
    manualResumeRequiredRef.current = false;
    resetBothStreams(nextRange);
    setRefreshKey((value) => value + 1);
  };

  const handleSensorChange = (nextSensorId) => {
    if (isHistoryRateLimited() || nextSensorId === sensorId) return;
    manualResumeRequiredRef.current = false;
    resetBothStreams(range, nextSensorId);
    setRefreshKey((value) => value + 1);
  };

  const handleTablePageSizeChange = (nextPageSize) => {
    if (isHistoryRateLimited()) return;
    const parsed = Number.parseInt(nextPageSize, 10);
    if (
      !Number.isInteger(parsed) ||
      parsed < 1 ||
      parsed > 1000 ||
      parsed === tablePageSize
    )
      return;

    manualResumeRequiredRef.current = false;
    // A table page-size change resets only the table stream.
    preserveTableDataRef.current = false;
    setTablePageSize(parsed);
    setTableLoading(true);
    setTableError("");
    setTableItems([]);
    setTableQuery(null);
    setTableNextContinuation(null);
    setTableLoadMoreError("");
  };

  const refreshCurrentSelection = ({ preserveData = true } = {}) => {
    const current = selectionRef.current;
    manualResumeRequiredRef.current = false;
    resetBothStreams(current.range, current.sensorId, { preserveData });
    setRefreshKey((value) => value + 1);
  };
  const refreshCurrentSelectionRef = useRef(refreshCurrentSelection);
  refreshCurrentSelectionRef.current = refreshCurrentSelection;

  const handleReloadHistory = () => {
    if (isHistoryRateLimited()) return;
    refreshCurrentSelection({ preserveData: true });
  };

  // Do not refresh on every sensor.updated WebSocket message. Poll at most once
  // every 30 seconds, only when the current scan is idle and the tab is visible.
  // Keep the last successful chart/table visible while the replacement snapshot loads.
  useEffect(() => {
    if (!isHistoryApiEnabled) return undefined;
    const timer = window.setInterval(() => {
      if (document.visibilityState !== "visible") return;
      if (pageBusyRef.current || Date.now() < rateLimitUntilRef.current) return;
      if (manualResumeRequiredRef.current) return;
      refreshCurrentSelectionRef.current?.({ preserveData: true });
    }, HISTORY_AUTO_REFRESH_INTERVAL_MS);
    return () => window.clearInterval(timer);
  }, []);

  const handleLoadMoreTable = async () => {
    if (
      isHistoryRateLimited() ||
      !tableNextContinuation ||
      tableLoadingMore
    ) return;
    manualResumeRequiredRef.current = false;
    setTableLoadingMore(true);
    setTableLoadMoreError("");
    try {
      const result = await historyService.getNextPage({
        continuation: tableNextContinuation,
      });
      setTableItems((current) => appendUniqueEvents(current, result.items));
      setTableNextContinuation(result.nextContinuation);
      setKnownSensorIds((current) =>
        [
          ...new Set([
            ...current,
            ...result.items.map((event) => event.sensor_id).filter(Boolean),
          ]),
        ].sort(),
      );
    } catch (loadError) {
      registerRateLimit(loadError);
      manualResumeRequiredRef.current = true;
      setTableLoadMoreError(getErrorMessage(loadError));
    } finally {
      setTableLoadingMore(false);
    }
  };

  const handleLoadMoreChart = async () => {
    if (
      isHistoryRateLimited() ||
      !chartNextContinuation ||
      chartLoadingMore
    ) return;
    manualResumeRequiredRef.current = false;
    setChartLoadingMore(true);
    setChartLoadMoreError("");
    setChartError("");
    let currentItems = chartItems;
    try {
      let cursor = chartNextContinuation;
      let pagesLoaded = 0;
      const seenCursors = new Set();

      while (cursor) {
        if (seenCursors.has(cursor)) {
          throw new Error(
            "Backend lặp continuation token; đã dừng tải để tránh vòng lặp vô hạn.",
          );
        }
        seenCursors.add(cursor);
        await new Promise((resolve) =>
          window.setTimeout(resolve, CHART_PAGE_REQUEST_GAP_MS),
        );
        if (isHistoryRateLimited()) {
          manualResumeRequiredRef.current = true;
          break;
        }
        const result = await historyService.getNextPage({
          continuation: cursor,
        });
        currentItems = appendUniqueEvents(currentItems, result.items);
        cursor = result.nextContinuation;
        pagesLoaded += 1;
        setChartNextContinuation(cursor);
        setChartPagesLoaded((current) => current + 1);
      }

      setChartItems(currentItems);
      setChartNextContinuation(cursor);
      if (cursor) manualResumeRequiredRef.current = true;
    } catch (loadError) {
      registerRateLimit(loadError);
      manualResumeRequiredRef.current = true;
      setChartItems(currentItems);
      setChartLoadMoreError(getErrorMessage(loadError));
    } finally {
      setChartLoadingMore(false);
    }
  };

  const handleExportCsv = () => {
    if (tableItems.length === 0) return;
    const csv =
      source === "backend"
        ? buildBackendCsv(tableItems)
        : buildMockCsv(tableItems);
    const blob = new Blob(["\uFEFF", csv], { type: "text/csv;charset=utf-8;" });
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = `mi-chan-sensor-history-${range}-${new Date().toISOString().slice(0, 10)}.csv`;
    document.body.appendChild(link);
    link.click();
    link.remove();
    window.setTimeout(() => URL.revokeObjectURL(url), 1000);
  };

  const rangeLabel =
    ranges.find((item) => item.value === range)?.label || range;
  const chartTitle =
    source === "backend"
      ? "Nhiệt độ & độ ẩm theo thời điểm đo"
      : "Temperature & Humidity (Mock)";
  const chartWindowForDisplay = chartQuery || tableQuery || rangeWindow;

  return (
    <div className="space-y-6 p-6">
      <div className="flex flex-wrap items-center gap-2">
        {ranges.map((item) => (
          <button
            key={item.value}
            type="button"
            onClick={() => handleRangeChange(item.value)}
            disabled={historyRetryWaitSeconds > 0 || tableLoading || tableLoadingMore || chartLoading || chartLoadingMore}
            className={`rounded-lg border px-3 py-1.5 text-sm font-medium transition ${range === item.value ? "border-cyan-500/30 bg-cyan-500/20 text-cyan-300" : "border-transparent text-slate-400 hover:bg-white/5 hover:text-white"}`}
          >
            {item.label}
          </button>
        ))}

        <button
          type="button"
          onClick={handleReloadHistory}
          disabled={historyRetryWaitSeconds > 0 || tableLoading || tableLoadingMore || chartLoadingMore}
          className="rounded-lg bg-white/5 px-3 py-1.5 text-sm font-medium text-slate-300 transition hover:bg-white/10 disabled:cursor-wait disabled:opacity-40"
        >
          Làm mới
        </button>

        {source === "backend" && (
          <>
            <label className="ml-1 flex items-center gap-2 text-xs text-slate-400">
              Sensor
              <select
                value={sensorId}
                onChange={(event) => handleSensorChange(event.target.value)}
                disabled={historyRetryWaitSeconds > 0 || tableLoading || chartLoadingMore || tableLoadingMore}
                className="rounded-lg border border-white/10 bg-[#0f1629] px-2.5 py-2 text-xs text-slate-200 outline-none focus:border-cyan-500/50"
              >
                <option value="">Tất cả cảm biến</option>
                {knownSensorIds.map((id) => (
                  <option key={id} value={id}>
                    {getSensorLabel(id)} · {id}
                  </option>
                ))}
              </select>
            </label>
            <label className="flex items-center gap-2 text-xs text-slate-400">
              Mỗi trang log
              <select
                value={tablePageSize}
                onChange={(event) =>
                  handleTablePageSizeChange(event.target.value)
                }
                disabled={historyRetryWaitSeconds > 0 || tableLoading || tableLoadingMore}
                className="rounded-lg border border-white/10 bg-[#0f1629] px-2.5 py-2 text-xs text-slate-200 outline-none focus:border-cyan-500/50"
              >
                {PAGE_SIZES.map((size) => (
                  <option key={size} value={size}>
                    {size}
                  </option>
                ))}
              </select>
            </label>
          </>
        )}

        <button
          type="button"
          onClick={handleExportCsv}
          disabled={tableLoading || tableLoadingMore || tableItems.length === 0}
          className="ml-auto flex items-center gap-1.5 rounded-lg bg-white/5 px-3 py-1.5 text-sm font-medium text-slate-300 transition hover:bg-white/10 disabled:cursor-not-allowed disabled:opacity-40"
        >
          <span className="h-3 w-3">
            <ExportIcon />
          </span>
          Export CSV ({tableItems.length})
        </button>
      </div>

      {historyRetryWaitSeconds > 0 && (
        <div
          role="status"
          className="rounded-xl border border-amber-400/20 bg-amber-500/10 px-4 py-3 text-sm text-amber-100"
        >
          Backend đang giới hạn tần suất đọc. Chờ {historyRetryWaitSeconds} giây
          theo `Retry-After` rồi bạn có thể chủ động tải lại. History sẽ không tự
          gửi lại request bị giới hạn.
        </div>
      )}

      <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-slate-500">
        <div className="flex flex-wrap items-center gap-2">
          <span
            className={`rounded-full border px-2 py-1 font-semibold ${source === "backend" ? "border-cyan-400/20 bg-cyan-500/10 text-cyan-300" : "border-amber-400/20 bg-amber-500/10 text-amber-300"}`}
          >
            {source === "backend" ? "BACKEND API v1.0.0" : "MOCK DATA"}
          </span>
          <span>{rangeLabel}</span>
          {chartWindowForDisplay?.from && chartWindowForDisplay?.to && (
            <span>
              · {formatDateTime(chartWindowForDisplay.from)} –{" "}
              {formatDateTime(chartWindowForDisplay.to)}
            </span>
          )}
          {lastRefreshedAt && (
            <span>· Cập nhật lúc {formatDateTime(lastRefreshedAt.toISOString())}</span>
          )}
        </div>
        {source === "backend" ? (
          <span>
            {tableItems.length} bản ghi trong bảng
            {tableNextContinuation ? " · Còn trang log" : " · Đã hết trang log"}
          </span>
        ) : (
          <span>{tableItems.length} bản ghi</span>
        )}
      </div>

      {tableError && (
        <div
          role="alert"
          className="flex items-start justify-between gap-3 rounded-xl border border-red-500/30 bg-red-500/10 px-4 py-3"
        >
          <p className="text-sm leading-6 text-red-200">{tableError}</p>
          <button
            type="button"
            onClick={handleReloadHistory}
            disabled={historyRetryWaitSeconds > 0}
            className="shrink-0 rounded-lg bg-white/10 px-3 py-1.5 text-sm text-slate-200 hover:bg-white/15"
          >
            Thử lại
          </button>
        </div>
      )}

      <section className="rounded-2xl border border-white/5 bg-[#162040] p-5">
        <div className="mb-4 flex flex-wrap items-start justify-between gap-3">
          <div className="min-w-0 flex-1">
            <h2 className="text-sm font-semibold text-white">{chartTitle}</h2>
            <p className="mt-1 text-[11px] text-slate-500">
              {source === "backend"
                ? `Biểu đồ có cursor riêng, độc lập với bảng và quét toàn bộ khoảng thời gian đã chọn. Mỗi request lấy tối đa ${CHART_FETCH_PAGE_SIZE} event, có giãn cách để bảo vệ quota Backend. Dữ liệu được rút gọn thành ${chartSampleCount} mốc thời gian chia đều cho ${chartDivisionCount} khoảng.`
                : "Biểu đồ sử dụng dữ liệu lịch sử Mock."}
            </p>
            {source === "backend" && loadedChartCoverage && (
              <p className="mt-1 text-[10px] text-slate-400">
                Phạm vi event DHT đã quét:{" "}
                {formatDateTime(loadedChartCoverage.from)} –{" "}
                {formatDateTime(loadedChartCoverage.to)}
              </p>
            )}
          </div>
          <div className="flex shrink-0 flex-col items-end gap-2">
            <span className="text-[10px] text-slate-500">
              {source === "backend"
                ? `${chartPointCount}/${chartSampleCount} mốc có dữ liệu · ${chartDhtEventCount} event DHT đã quét`
                : `${chartData.length} điểm DHT`}
            </span>
            {source === "backend" && (
              <span className="text-[10px] text-cyan-200">
                {chartLoading || chartLoadingMore
                  ? `Đang quét toàn bộ lịch sử · ${chartPagesLoaded} trang`
                  : chartNextContinuation
                    ? `Đã quét ${chartPagesLoaded} trang · còn dữ liệu chờ tiếp tục`
                    : `Đã quét hết ${chartPagesLoaded} trang trong khoảng chọn`}
              </span>
            )}
            {source === "backend" && !chartLoading && chartNextContinuation && (
              <button
                type="button"
                onClick={handleLoadMoreChart}
                disabled={historyRetryWaitSeconds > 0 || chartLoadingMore}
                className="rounded-lg border border-cyan-400/20 bg-cyan-500/10 px-3 py-2 text-[11px] font-semibold text-cyan-200 transition hover:bg-cyan-500/20 disabled:cursor-wait disabled:opacity-50"
              >
                {historyRetryWaitSeconds > 0
                  ? `Chờ ${historyRetryWaitSeconds}s để tải tiếp`
                  : chartLoadingMore
                    ? "Đang tải mốc biểu đồ…"
                    : "Tiếp tục quét phần lịch sử còn lại"}
              </button>
            )}
          </div>
        </div>

        {chartError && (
          <div
            role="alert"
            className="mb-3 rounded-lg border border-red-500/20 bg-red-500/10 px-3 py-2 text-xs text-red-200"
          >
            {chartError}
          </div>
        )}
        {chartLoadMoreError && (
          <div
            role="alert"
            className="mb-3 rounded-lg border border-red-500/20 bg-red-500/10 px-3 py-2 text-xs text-red-200"
          >
            {chartLoadMoreError}
          </div>
        )}

        {(
          source === "backend"
            ? chartLoading && chartItems.length === 0
            : tableLoading
        ) ? (
          <div className="flex h-[230px] items-center justify-center text-sm text-slate-400">
            {source === "backend"
              ? "Đang tải dữ liệu độc lập cho biểu đồ…"
              : "Đang tải dữ liệu lịch sử…"}
          </div>
        ) : chartData.length === 0 && !shouldRenderBackendChart ? (
          <div className="flex h-[230px] items-center justify-center text-sm text-slate-400">
            Chưa có event nhiệt độ/độ ẩm trong dữ liệu lịch sử.
          </div>
        ) : (
          <div className="relative">
            <ResponsiveContainer width="100%" height={230}>
              <LineChart
                data={chartData}
                margin={{ top: 8, right: 12, left: -16, bottom: 4 }}
              >
                <CartesianGrid
                  strokeDasharray="3 3"
                  stroke="rgba(255,255,255,0.05)"
                />
                <XAxis
                  dataKey={source === "backend" ? "timestamp" : "label"}
                  type={source === "backend" ? "number" : "category"}
                  scale={source === "backend" ? "time" : undefined}
                  domain={
                    shouldRenderBackendChart
                      ? backendChartWindow.domain
                      : ["auto", "auto"]
                  }
                  ticks={
                    shouldRenderBackendChart
                      ? backendChartWindow.ticks
                      : undefined
                  }
                  allowDataOverflow={shouldRenderBackendChart}
                  tickFormatter={
                    shouldRenderBackendChart
                      ? (value) => formatChartAxisTime(value, range)
                      : undefined
                  }
                  interval={0}
                  tick={{ fill: "#64748b", fontSize: range === "7d" ? 8 : 10 }}
                  axisLine={false}
                  tickLine={false}
                  minTickGap={0}
                />
                <YAxis
                  tick={{ fill: "#64748b", fontSize: 10 }}
                  axisLine={false}
                  tickLine={false}
                />
                <Tooltip
                  content={source === "backend" ? <BackendChartTooltip /> : undefined}
                  labelFormatter={(value) =>
                    source === "backend" ? formatDateTime(Number(value)) : value
                  }
                  contentStyle={{
                    background: "#0f1629",
                    border: "1px solid rgba(255,255,255,0.1)",
                    borderRadius: 10,
                    fontSize: 12,
                  }}
                />
                <Legend
                  iconType="circle"
                  wrapperStyle={{ fontSize: 11, color: "#94a3b8" }}
                />
                <Line
                  type="monotone"
                  dataKey="temp"
                  name="Nhiệt độ °C"
                  stroke="#f97316"
                  strokeWidth={2}
                  dot={{ r: 2 }}
                  connectNulls={false}
                  isAnimationActive={false}
                />
                <Line
                  type="monotone"
                  dataKey="hum"
                  name="Độ ẩm %"
                  stroke="#22d3ee"
                  strokeWidth={2}
                  dot={{ r: 2 }}
                  connectNulls={false}
                  isAnimationActive={false}
                />
              </LineChart>
            </ResponsiveContainer>
            {shouldRenderBackendChart &&
              chartDhtEventCount === 0 &&
              !chartLoading && (
                <div className="pointer-events-none absolute inset-0 flex items-center justify-center text-sm text-slate-400">
                  Chưa có event nhiệt độ/độ ẩm trong khoảng thời gian đã chọn.
                </div>
              )}
          </div>
        )}
      </section>

      <section className="overflow-hidden rounded-2xl border border-white/5 bg-[#162040]">
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-white/5 px-4 py-3">
          <div>
            <h2 className="text-sm font-semibold text-white">Sensor Logs</h2>
            <p className="mt-1 text-[10px] text-slate-500">
              Bảng có cursor và phân trang độc lập với biểu đồ. Thứ tự hiện theo
              Backend trả về; sắp xếp mới nhất trước sẽ được bổ sung khi Backend
              chốt `order=desc`.
            </p>
          </div>
          <span className="font-mono text-[10px] text-slate-500">
            {tableLoading ? "Đang tải…" : `${tableItems.length} records đã tải`}
          </span>
        </div>

        {tableLoading ? (
          <div className="px-4 py-10 text-center text-sm text-slate-400">
            Đang tải nhật ký cảm biến…
          </div>
        ) : source === "backend" ? (
          <BackendHistoryTable items={tableItems} />
        ) : (
          <MockHistoryTable items={tableItems} />
        )}

        {tableLoadMoreError && (
          <div
            role="alert"
            className="mx-4 my-3 rounded-lg border border-red-500/20 bg-red-500/10 px-3 py-2 text-xs text-red-200"
          >
            {tableLoadMoreError}
            <button
              type="button"
              onClick={handleReloadHistory}
              className="ml-2 underline"
            >
              Bắt đầu truy vấn mới
            </button>
          </div>
        )}

        {source === "backend" && tableNextContinuation && !tableLoading && (
          <div className="flex flex-wrap items-center justify-between gap-3 border-t border-white/5 px-4 py-3">
            <p className="text-[11px] text-slate-500">
              Bảng tải riêng {tablePageSize} event mỗi lần. CSV chỉ xuất{" "}
              {tableItems.length} bản ghi đã tải trong bảng.
            </p>
            <button
              type="button"
              onClick={handleLoadMoreTable}
              disabled={historyRetryWaitSeconds > 0 || tableLoadingMore}
              className="rounded-lg border border-cyan-400/20 bg-cyan-500/10 px-3 py-2 text-xs font-semibold text-cyan-200 transition hover:bg-cyan-500/20 disabled:cursor-wait disabled:opacity-50"
            >
              {tableLoadingMore ? "Đang tải bản ghi…" : "Tải thêm bản ghi"}
            </button>
          </div>
        )}
      </section>

      {source === "backend" &&
        tableItems.length > 0 &&
        tableNextContinuation && (
          <p className="text-[11px] text-amber-200/80">
            Export CSV chỉ xuất {tableItems.length} event đã tải trong bảng.
            Việc tải thêm dữ liệu biểu đồ không làm tăng số bản ghi CSV.
          </p>
        )}
    </div>
  );
}
