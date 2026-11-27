import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { ExportIcon } from "../components/icons/Icons";
import { isHistoryApiEnabled } from "../api/client";
import { getHistoryWindow, historyService } from "../services/historyService";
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

const HISTORY_AUTO_REFRESH_INTERVAL_MS = 30_000;
const CHART_SENSOR_IDS = {
  dht11: import.meta.env.VITE_HISTORY_DHT_SENSOR_ID || "dht-01",
  ldr: import.meta.env.VITE_HISTORY_LDR_SENSOR_ID || "ldr-01",
};
const CHART_POINT_COUNTS = { today: 11, "24h": 13, "7d": 15 };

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

function buildBackendChartRows(response) {
  if (!response || !Array.isArray(response.series)) return [];
  const rowsByTimestamp = new Map();

  for (const series of response.series) {
    for (const point of series.points || []) {
      const timestamp = Date.parse(point.bucket_at || "");
      if (!Number.isFinite(timestamp)) continue;

      const row = rowsByTimestamp.get(timestamp) || { timestamp };
      const isValid =
        point.quality === "VALID" && typeof point.value === "number";
      row[series.quantity] = isValid ? point.value : null;
      row[`${series.quantity}MeasuredAt`] = point.measured_at;
      row[`${series.quantity}Quality`] = point.quality;
      row[`${series.quantity}SampleCount`] = point.sample_count;
      rowsByTimestamp.set(timestamp, row);
    }
  }

  return [...rowsByTimestamp.values()].sort(
    (left, right) => left.timestamp - right.timestamp,
  );
}

function buildMockChartRows(items) {
  return (Array.isArray(items) ? items : []).map((row) => ({
    label: row.time,
    temperature: row.temp ?? null,
    humidity: row.hum ?? null,
    light: row.light ?? null,
  }));
}

function BackendDhtTooltip({ active, payload, label }) {
  if (!active || !Array.isArray(payload) || payload.length === 0) return null;
  const sample = payload[0]?.payload || {};
  const metrics = [
    {
      key: "temperature",
      label: "Nhiệt độ",
      color: "text-orange-400",
      unit: "°C",
    },
    {
      key: "humidity",
      label: "Độ ẩm",
      color: "text-cyan-400",
      unit: "%",
    },
  ];

  return (
    <div className="rounded-lg border border-white/10 bg-[#0f1629] px-3 py-2 text-xs shadow-xl">
      <p className="font-semibold text-slate-100">Mốc biểu đồ</p>
      <p className="mt-0.5 text-slate-300">{formatDateTime(Number(label))}</p>
      <div className="mt-2 space-y-2">
        {metrics.map((metric) => (
          <div key={metric.key}>
            <p className={metric.color}>
              {metric.label}: {sample[metric.key] ?? "—"}
              {sample[metric.key] !== null && sample[metric.key] !== undefined
                ? ` ${metric.unit}`
                : ""}
            </p>
            <p className="text-[10px] text-slate-500">
              {sample[`${metric.key}Quality`] || "NO_DATA"} ·{" "}
              {sample[`${metric.key}SampleCount`] ?? 0} mẫu
              {sample[`${metric.key}MeasuredAt`]
                ? ` · đo lúc ${formatDateTime(sample[`${metric.key}MeasuredAt`])}`
                : ""}
            </p>
          </div>
        ))}
      </div>
    </div>
  );
}

function BackendLightTooltip({ active, payload, label }) {
  if (!active || !Array.isArray(payload) || payload.length === 0) return null;
  const sample = payload[0]?.payload || {};
  return (
    <div className="rounded-lg border border-white/10 bg-[#0f1629] px-3 py-2 text-xs shadow-xl">
      <p className="font-semibold text-slate-100">Mốc biểu đồ</p>
      <p className="mt-0.5 text-slate-300">{formatDateTime(Number(label))}</p>
      <p className="mt-2 text-yellow-400">
        Ánh sáng: {sample.light ?? "—"}
        {sample.light !== null && sample.light !== undefined ? " raw" : ""}
      </p>
      <p className="text-[10px] text-slate-500">
        {sample.lightQuality || "NO_DATA"} · {sample.lightSampleCount ?? 0} mẫu
        {sample.lightMeasuredAt
          ? ` · đo lúc ${formatDateTime(sample.lightMeasuredAt)}`
          : ""}
      </p>
    </div>
  );
}

function SensorChartCard({
  title,
  description,
  data,
  source,
  query,
  range,
  loading,
  error,
  lines,
  tooltip,
  noDataMessage,
}) {
  const isBackend = source === "backend";
  const start = Date.parse(query?.from || "");
  const end = Date.parse(query?.to || "");
  const hasBackendWindow =
    isBackend && Number.isFinite(start) && Number.isFinite(end) && end > start;
  // Keep the chart visible when at least one series has data. For the summary,
  // however, count a bucket only when every quantity shown in this chart is
  // valid. This means DHT11 requires both temperature and humidity; LDR only
  // requires light.
  const hasValidValue = data.some((point) =>
    lines.some(
      (line) =>
        typeof point[line.dataKey] === "number" &&
        Number.isFinite(point[line.dataKey]),
    ),
  );
  const validCount = isBackend
    ? data.filter((point) =>
        lines.every((line) => {
          const value = point[line.dataKey];
          const sampleCount = Number(point[`${line.dataKey}SampleCount`]);
          return (
            point[`${line.dataKey}Quality`] === "VALID" &&
            typeof value === "number" &&
            Number.isFinite(value) &&
            Number.isFinite(sampleCount) &&
            sampleCount > 0
          );
        }),
      ).length
    : 0;
  const expectedCount =
    Number(query?.point_count) || CHART_POINT_COUNTS[range] || data.length;
  const xTicks = hasBackendWindow
    ? data.map((point) => point.timestamp).filter(Number.isFinite)
    : undefined;

  return (
    <section className="rounded-2xl border border-white/5 bg-[#162040] p-5">
      <div className="mb-4 flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0 flex-1">
          <h2 className="text-sm font-semibold text-white">{title}</h2>
          <p className="mt-1 text-[11px] text-slate-500">{description}</p>
          {isBackend && query && (
            <p className="mt-1 text-[10px] text-slate-400">
              {query.point_count} mốc đại diện · {formatDateTime(query.from)} –{" "}
              {formatDateTime(query.to)}
            </p>
          )}
        </div>
        <span className="shrink-0 text-[10px] text-slate-500">
          {isBackend
            ? `${validCount}/${expectedCount} mốc đủ số đo`
            : `${data.length} điểm Mock`}
          {loading && data.length > 0 ? " · đang cập nhật" : ""}
        </span>
      </div>

      {error && (
        <div
          role="alert"
          className="mb-3 rounded-lg border border-red-500/20 bg-red-500/10 px-3 py-2 text-xs text-red-200"
        >
          {error}
        </div>
      )}

      {loading && data.length === 0 ? (
        <div className="flex h-[230px] items-center justify-center text-sm text-slate-400">
          Đang tải dữ liệu biểu đồ…
        </div>
      ) : data.length === 0 ? (
        <div className="flex h-[230px] items-center justify-center text-sm text-slate-400">
          {noDataMessage}
        </div>
      ) : (
        <div className="relative">
          <ResponsiveContainer width="100%" height={230}>
            <LineChart
              data={data}
              margin={{ top: 8, right: 12, left: -16, bottom: 4 }}
            >
              <CartesianGrid
                strokeDasharray="3 3"
                stroke="rgba(255,255,255,0.05)"
              />
              <XAxis
                dataKey={isBackend ? "timestamp" : "label"}
                type={isBackend ? "number" : "category"}
                scale={isBackend ? "time" : undefined}
                domain={hasBackendWindow ? [start, end] : ["auto", "auto"]}
                ticks={xTicks}
                allowDataOverflow={hasBackendWindow}
                tickFormatter={
                  hasBackendWindow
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
                content={isBackend ? tooltip : undefined}
                labelFormatter={(value) =>
                  isBackend ? formatDateTime(Number(value)) : value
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
              {lines.map((line) => (
                <Line
                  key={line.dataKey}
                  type="monotone"
                  dataKey={line.dataKey}
                  name={line.name}
                  stroke={line.stroke}
                  strokeWidth={2}
                  dot={{ r: 2 }}
                  connectNulls={false}
                  isAnimationActive={false}
                />
              ))}
            </LineChart>
          </ResponsiveContainer>
          {!hasValidValue && !loading && (
            <div className="pointer-events-none absolute inset-0 flex items-center justify-center text-sm text-slate-400">
              {noDataMessage}
            </div>
          )}
        </div>
      )}
    </section>
  );
}

export default function HistoryPage() {
  const [range, setRange] = useState("today");
  const [rangeWindow, setRangeWindow] = useState(() =>
    getHistoryWindow("today"),
  );
  const [tablePageSize, setTablePageSize] = useState(100);
  const [tableItems, setTableItems] = useState([]);
  const [tableMockChart, setTableMockChart] = useState([]);
  const [tableQuery, setTableQuery] = useState(null);
  const [tableNextContinuation, setTableNextContinuation] = useState(null);
  const [tableLoading, setTableLoading] = useState(true);
  const [tableLoadingMore, setTableLoadingMore] = useState(false);
  const [tableError, setTableError] = useState("");
  const [tableLoadMoreError, setTableLoadMoreError] = useState("");

  const [dhtChartResponse, setDhtChartResponse] = useState(null);
  const [ldrChartResponse, setLdrChartResponse] = useState(null);
  const [chartLoading, setChartLoading] = useState(isHistoryApiEnabled);
  const [dhtChartError, setDhtChartError] = useState("");
  const [ldrChartError, setLdrChartError] = useState("");

  const [source, setSource] = useState(
    isHistoryApiEnabled ? "backend" : "mock",
  );
  const [tableRefreshKey, setTableRefreshKey] = useState(0);
  const [chartRefreshKey, setChartRefreshKey] = useState(0);
  const [historyRetryWaitSeconds, setHistoryRetryWaitSeconds] = useState(0);
  const [lastRefreshedAt, setLastRefreshedAt] = useState(null);

  const rateLimitUntilRef = useRef(0);
  const manualResumeRequiredRef = useRef(false);
  const chartAutoRefreshPausedRef = useRef(false);
  const chartInFlightRef = useRef(false);
  const tableControllersRef = useRef(new Set());
  const tableGenerationRef = useRef(0);

  const registerRateLimit = useCallback((error) => {
    if (error?.status !== 429 && error?.code !== "RATE_LIMITED") return 0;

    const retryAfter = Number(error?.retryAfter);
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

  const isHistoryRateLimited = () => Date.now() < rateLimitUntilRef.current;

  useEffect(() => {
    if (historyRetryWaitSeconds <= 0) return undefined;
    const timer = window.setTimeout(() => {
      setHistoryRetryWaitSeconds((current) => Math.max(0, current - 1));
    }, 1000);
    return () => window.clearTimeout(timer);
  }, [historyRetryWaitSeconds]);

  // Sensor Logs owns its first-page query and cursor. A range/filter/page-size
  // change aborts both the current first-page request and any pending cursor page.
  useEffect(() => {
    const generation = tableGenerationRef.current + 1;
    tableGenerationRef.current = generation;
    tableControllersRef.current.forEach((controller) => controller.abort());
    tableControllersRef.current.clear();
    setTableLoadingMore(false);

    const controller = new AbortController();
    tableControllersRef.current.add(controller);
    setTableLoading(true);

    historyService
      .getFirstPage({
        range,
        sensorId: "",
        pageSize: tablePageSize,
        window: rangeWindow,
        signal: controller.signal,
      })
      .then((result) => {
        if (
          controller.signal.aborted ||
          generation !== tableGenerationRef.current
        )
          return;
        if (!Array.isArray(result?.items)) {
          throw new Error("Dữ liệu Sensor Logs không đúng định dạng.");
        }

        setTableItems(result.items);
        setTableMockChart(result.mockChart || []);
        setSource(result.source);
        setTableQuery(result.query);
        setTableNextContinuation(result.nextContinuation);
        setTableError("");
        setTableLoadMoreError("");
        setLastRefreshedAt(new Date());
      })
      .catch((loadError) => {
        if (
          controller.signal.aborted ||
          generation !== tableGenerationRef.current
        )
          return;
        registerRateLimit(loadError);
        setTableError(getErrorMessage(loadError));
      })
      .finally(() => {
        tableControllersRef.current.delete(controller);
        if (
          !controller.signal.aborted &&
          generation === tableGenerationRef.current
        ) {
          setTableLoading(false);
        }
      });

    return () => {
      tableControllersRef.current.forEach((activeController) =>
        activeController.abort(),
      );
      tableControllersRef.current.clear();
    };
  }, [
    range,
    tablePageSize,
    tableRefreshKey,
    rangeWindow.from,
    rangeWindow.to,
    registerRateLimit,
  ]);

  // Two bounded chart requests replace the old many-page Sensor Logs scan.
  // They are intentionally sequential: DHT11 first, then LDR, each with its
  // own sensor_id and the same selected interval/point_count.
  useEffect(() => {
    if (!isHistoryApiEnabled) return undefined;

    const controller = new AbortController();
    const chartWindow = getHistoryWindow(range);
    chartInFlightRef.current = true;
    setChartLoading(true);
    setDhtChartError("");
    setLdrChartError("");

    const loadCharts = async () => {
      let dhtSucceeded = false;
      let ldrSucceeded = false;
      try {
        const pointCount = CHART_POINT_COUNTS[range] || 13;
        try {
          const dhtResult = await historyService.getChart({
            sensorId: CHART_SENSOR_IDS.dht11,
            window: chartWindow,
            pointCount,
            signal: controller.signal,
          });
          if (controller.signal.aborted) return;
          setDhtChartResponse(dhtResult);
          dhtSucceeded = true;
        } catch (error) {
          if (controller.signal.aborted) return;
          registerRateLimit(error);
          setDhtChartError(getErrorMessage(error));
          if (error?.status === 429 || error?.code === "RATE_LIMITED") return;
        }

        if (controller.signal.aborted || Date.now() < rateLimitUntilRef.current)
          return;

        try {
          const ldrResult = await historyService.getChart({
            sensorId: CHART_SENSOR_IDS.ldr,
            window: chartWindow,
            pointCount,
            signal: controller.signal,
          });
          if (controller.signal.aborted) return;
          setLdrChartResponse(ldrResult);
          ldrSucceeded = true;
        } catch (error) {
          if (controller.signal.aborted) return;
          registerRateLimit(error);
          setLdrChartError(getErrorMessage(error));
        }
      } finally {
        if (!controller.signal.aborted) {
          if (!dhtSucceeded || !ldrSucceeded) {
            chartAutoRefreshPausedRef.current = true;
          } else {
            chartAutoRefreshPausedRef.current = false;
          }
          chartInFlightRef.current = false;
          setChartLoading(false);
        }
      }
    };

    loadCharts().catch((error) => {
      if (!controller.signal.aborted) {
        chartAutoRefreshPausedRef.current = true;
        chartInFlightRef.current = false;
        setChartLoading(false);
        setDhtChartError(getErrorMessage(error));
      }
    });

    return () => {
      controller.abort();
      chartInFlightRef.current = false;
    };
  }, [range, chartRefreshKey, registerRateLimit]);

  // Poll only the two compact chart endpoints every 30 seconds. The log table
  // and its cursor stay untouched until the user changes its filter or reloads.
  useEffect(() => {
    if (!isHistoryApiEnabled) return undefined;
    const timer = window.setInterval(() => {
      if (document.visibilityState !== "visible") return;
      if (chartInFlightRef.current) return;
      if (Date.now() < rateLimitUntilRef.current) return;
      if (manualResumeRequiredRef.current || chartAutoRefreshPausedRef.current)
        return;
      setChartRefreshKey((current) => current + 1);
    }, HISTORY_AUTO_REFRESH_INTERVAL_MS);
    return () => window.clearInterval(timer);
  }, []);

  const dhtChartData = useMemo(
    () =>
      source === "backend"
        ? buildBackendChartRows(dhtChartResponse)
        : buildMockChartRows(tableMockChart),
    [source, dhtChartResponse, tableMockChart],
  );
  const ldrChartData = useMemo(
    () =>
      source === "backend"
        ? buildBackendChartRows(ldrChartResponse)
        : buildMockChartRows(tableMockChart),
    [source, ldrChartResponse, tableMockChart],
  );

  const handleRangeChange = (nextRange) => {
    if (isHistoryRateLimited() || nextRange === range) return;
    const nextWindow = getHistoryWindow(nextRange);
    manualResumeRequiredRef.current = false;
    chartAutoRefreshPausedRef.current = false;
    setRange(nextRange);
    setRangeWindow(nextWindow);
    setTableLoading(true);
    setTableItems([]);
    setTableMockChart([]);
    setTableQuery(null);
    setTableNextContinuation(null);
    setTableError("");
    setTableLoadMoreError("");
    setDhtChartResponse(null);
    setLdrChartResponse(null);
    setChartLoading(isHistoryApiEnabled);
    setDhtChartError("");
    setLdrChartError("");
  };

  const handleTablePageSizeChange = (nextPageSize) => {
    if (isHistoryRateLimited()) return;
    const parsed = Number.parseInt(nextPageSize, 10);
    if (
      !Number.isInteger(parsed) ||
      parsed < 1 ||
      parsed > 1000 ||
      parsed === tablePageSize
    ) {
      return;
    }
    setTablePageSize(parsed);
    setTableLoading(true);
    setTableItems([]);
    setTableQuery(null);
    setTableNextContinuation(null);
    setTableError("");
    setTableLoadMoreError("");
  };

  const handleReloadHistory = () => {
    if (isHistoryRateLimited()) return;
    manualResumeRequiredRef.current = false;
    chartAutoRefreshPausedRef.current = false;
    setRangeWindow(getHistoryWindow(range));
    setTableLoading(true);
    setTableError("");
    setTableLoadMoreError("");
    setChartLoading(isHistoryApiEnabled);
    setDhtChartError("");
    setLdrChartError("");
    setTableRefreshKey((current) => current + 1);
    setChartRefreshKey((current) => current + 1);
  };

  const handleLoadMoreTable = async () => {
    if (isHistoryRateLimited() || !tableNextContinuation || tableLoadingMore)
      return;
    const generation = tableGenerationRef.current;
    const controller = new AbortController();
    tableControllersRef.current.add(controller);
    setTableLoadingMore(true);
    setTableLoadMoreError("");

    try {
      const result = await historyService.getNextPage({
        continuation: tableNextContinuation,
        signal: controller.signal,
      });
      if (
        controller.signal.aborted ||
        generation !== tableGenerationRef.current
      )
        return;
      setTableItems((current) => appendUniqueEvents(current, result.items));
      setTableNextContinuation(result.nextContinuation);
    } catch (error) {
      if (
        !controller.signal.aborted &&
        generation === tableGenerationRef.current
      ) {
        registerRateLimit(error);
        setTableLoadMoreError(getErrorMessage(error));
      }
    } finally {
      tableControllersRef.current.delete(controller);
      if (
        !controller.signal.aborted &&
        generation === tableGenerationRef.current
      ) {
        setTableLoadingMore(false);
      }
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

  const pointCount = CHART_POINT_COUNTS[range] || 13;
  const mockSource = source === "mock";
  const dhtQuery = dhtChartResponse?.query || null;
  const ldrQuery = ldrChartResponse?.query || null;
  const tableWindow = tableQuery || rangeWindow;
  const rangeLabel =
    ranges.find((item) => item.value === range)?.label || range;

  return (
    <div className="space-y-6 p-6">
      <div className="flex flex-wrap items-center gap-2">
        {ranges.map((item) => (
          <button
            key={item.value}
            type="button"
            onClick={() => handleRangeChange(item.value)}
            disabled={historyRetryWaitSeconds > 0}
            className={`rounded-lg border px-3 py-1.5 text-sm font-medium transition ${range === item.value ? "border-cyan-500/30 bg-cyan-500/20 text-cyan-300" : "border-transparent text-slate-400 hover:bg-white/5 hover:text-white"}`}
          >
            {item.label}
          </button>
        ))}

        <button
          type="button"
          onClick={handleReloadHistory}
          disabled={historyRetryWaitSeconds > 0}
          className="rounded-lg bg-white/5 px-3 py-1.5 text-sm font-medium text-slate-300 transition hover:bg-white/10 disabled:cursor-wait disabled:opacity-40"
        >
          {historyRetryWaitSeconds > 0
            ? `Thử lại sau ${historyRetryWaitSeconds}s`
            : "Làm mới"}
        </button>

        {source === "backend" && (
          <>
            <label className="flex items-center gap-2 text-xs text-slate-400">
              Mỗi trang log
              <select
                value={tablePageSize}
                onChange={(event) =>
                  handleTablePageSizeChange(event.target.value)
                }
                disabled={historyRetryWaitSeconds > 0}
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
          className="!ml-auto !inline-flex !h-8 !w-fit !min-w-0 !max-w-max !flex-none items-center justify-center gap-1.5 rounded-md bg-white/5 px-2 py-1 text-xs font-medium text-slate-300 transition hover:bg-white/10 disabled:cursor-not-allowed disabled:opacity-40"
          style={{
            width: "fit-content",
            height: "32px",
            padding: "4px 8px",
          }}
        >
          <span
            className="inline-flex shrink-0 items-center justify-center"
            style={{ width: "14px", height: "14px", flex: "0 0 14px" }}
          >
            <ExportIcon size={14} />
          </span>

          <span className="whitespace-nowrap">Export CSV</span>
        </button>
      </div>

      <div className="flex flex-wrap items-center justify-between gap-2 text-[11px] text-slate-500">
        <span>
          Khoảng {rangeLabel}: {formatDateTime(tableWindow.from)} –{" "}
          {formatDateTime(tableWindow.to)}
          {" · "}múi giờ ngày: Asia/Ho_Chi_Minh
        </span>
        <span>
          {lastRefreshedAt
            ? `Log cập nhật ${formatDateTime(lastRefreshedAt)}`
            : "Chưa tải log"}
        </span>
      </div>

      {tableError && (
        <div
          role="alert"
          className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-red-500/20 bg-red-500/10 px-3 py-2 text-xs text-red-200"
        >
          <span>{tableError}</span>
          <button
            type="button"
            onClick={handleReloadHistory}
            disabled={historyRetryWaitSeconds > 0}
            className="shrink-0 rounded-lg bg-white/10 px-3 py-1.5 text-sm text-slate-200 hover:bg-white/15 disabled:opacity-40"
          >
            Thử lại
          </button>
        </div>
      )}

      <SensorChartCard
        title="DHT11 · Nhiệt độ & độ ẩm"
        description={
          mockSource
            ? "Biểu đồ sử dụng dữ liệu lịch sử Mock."
            : `API chart DHT11 độc lập · sensor_id=${CHART_SENSOR_IDS.dht11} · ${pointCount} mốc đại diện. Bộ lọc bên trên chỉ tác động đến bảng Sensor Logs.`
        }
        data={dhtChartData}
        source={source}
        query={dhtQuery}
        range={range}
        loading={mockSource ? tableLoading : chartLoading}
        error={mockSource ? "" : dhtChartError}
        tooltip={<BackendDhtTooltip />}
        noDataMessage="Chưa có số đo nhiệt độ/độ ẩm hợp lệ trong khoảng thời gian đã chọn."
        lines={[
          { dataKey: "temperature", name: "Nhiệt độ °C", stroke: "#f97316" },
          { dataKey: "humidity", name: "Độ ẩm %", stroke: "#22d3ee" },
        ]}
      />

      <SensorChartCard
        title="LDR · Cường độ ánh sáng"
        description={
          mockSource
            ? "Biểu đồ sử dụng dữ liệu lịch sử Mock."
            : `API chart LDR độc lập · sensor_id=${CHART_SENSOR_IDS.ldr} · ${pointCount} mốc đại diện. Được tải sau yêu cầu DHT11.`
        }
        data={ldrChartData}
        source={source}
        query={ldrQuery}
        range={range}
        loading={mockSource ? tableLoading : chartLoading}
        error={mockSource ? "" : ldrChartError}
        tooltip={<BackendLightTooltip />}
        noDataMessage="Chưa có số đo ánh sáng hợp lệ trong khoảng thời gian đã chọn."
        lines={[
          { dataKey: "light", name: "Ánh sáng (raw)", stroke: "#eab308" },
        ]}
      />

      <section className="overflow-hidden rounded-2xl border border-white/5 bg-[#162040]">
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-white/5 px-4 py-3">
          <div>
            <h2 className="text-sm font-semibold text-white">Sensor Logs</h2>
            <p className="mt-1 text-[10px] text-slate-500">
              Bảng log có cursor riêng, mặc định lấy bản ghi mới nhất trước.
              REED vẫn được xem tại đây; chart dùng hai API riêng cho DHT11 và
              LDR.
            </p>
          </div>
          <span className="font-mono text-[10px] text-slate-500">
            {tableLoading ? "Đang tải…" : `${tableItems.length} records đã tải`}
          </span>
        </div>

        {tableLoading && tableItems.length === 0 ? (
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
              {tableItems.length} bản ghi đã tải.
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
            Export CSV chỉ xuất {tableItems.length} event đã tải trong bảng; tải
            thêm trang để đưa các event tiếp theo vào file.
          </p>
        )}
    </div>
  );
}
