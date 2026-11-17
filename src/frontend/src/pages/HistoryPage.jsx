import { useEffect, useState } from "react";
import { ExportIcon } from "../components/icons/Icons";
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
  { label: "Today", value: "today" },
  { label: "24 Hours", value: "24h" },
  { label: "7 Days", value: "7d" },
  { label: "Custom", value: "custom", disabled: true },
];

function formatValue(value) {
  return value === null || value === undefined || value === "" ? "—" : value;
}

export default function HistoryPage() {
  const [range, setRange] = useState("today");
  const [envHistory, setEnvHistory] = useState([]);
  const [sensorHistory, setSensorHistory] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [refreshKey, setRefreshKey] = useState(0);

  useEffect(() => {
    let isCurrent = true;

    Promise.all([
      historyService.getSensorHistory(range),
      historyService.getSensorLogs(range),
    ])
      .then(([chartResult, logsResult]) => {
        if (!isCurrent) return;
        if (chartResult?.success === false || logsResult?.success === false) {
          throw new Error(
            chartResult?.error?.message ||
              logsResult?.error?.message ||
              "Không thể tải lịch sử cảm biến.",
          );
        }
        if (
          !Array.isArray(chartResult?.data) ||
          !Array.isArray(logsResult?.data)
        ) {
          throw new Error("Dữ liệu lịch sử trả về không đúng định dạng.");
        }
        setEnvHistory(chartResult.data);
        setSensorHistory(logsResult.data);
      })
      .catch((loadError) => {
        if (!isCurrent) return;
        setError(
          loadError instanceof Error
            ? loadError.message
            : "Đã xảy ra lỗi khi tải lịch sử.",
        );
        setEnvHistory([]);
        setSensorHistory([]);
      })
      .finally(() => {
        if (isCurrent) setLoading(false);
      });

    return () => {
      isCurrent = false;
    };
  }, [range, refreshKey]);

  function handleRangeChange(nextRange) {
    if (nextRange === range) return;
    setLoading(true);
    setError("");
    setRange(nextRange);
  }

  function handleReloadHistory() {
    setLoading(true);
    setError("");
    setRefreshKey((current) => current + 1);
  }

  const handleExportCsv = () => {
    if (sensorHistory.length === 0) return;

    const headers = [
      "Timestamp",
      "Temperature (°C)",
      "Humidity (%)",
      "Light (lux)",
      "Status",
    ];
    const rows = sensorHistory.map((row) => [
      row.ts,
      row.temp,
      row.hum,
      row.light,
      row.status,
    ]);
    const csv = [headers, ...rows]
      .map((row) =>
        row
          .map((value) => `"${String(value ?? "").replaceAll('"', '""')}"`)
          .join(","),
      )
      .join("\n");

    const blob = new Blob(["\uFEFF", csv], { type: "text/csv;charset=utf-8;" });
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = `mi-chan-sensor-history-${range}.csv`;
    document.body.appendChild(link);
    link.click();
    link.remove();
    URL.revokeObjectURL(url);
  };

  return (
    <div className="p-6 space-y-6">
      <div className="flex items-center gap-2 flex-wrap">
        {ranges.map((item) => (
          <button
            key={item.value}
            type="button"
            onClick={() => handleRangeChange(item.value)}
            disabled={item.disabled || (loading && range === item.value)}
            title={
              item.disabled
                ? "Tùy chỉnh khoảng thời gian sẽ được bổ sung sau."
                : undefined
            }
            className={`px-3 py-1.5 rounded-lg text-sm font-medium transition ${range === item.value ? "bg-cyan-500/20 text-cyan-400 border border-cyan-500/30" : "text-slate-400 hover:text-white hover:bg-white/5"} ${item.disabled ? "opacity-40 cursor-not-allowed" : ""}`}
          >
            {item.label}
          </button>
        ))}
        <button
          type="button"
          onClick={handleExportCsv}
          disabled={loading || sensorHistory.length === 0}
          className="ml-auto px-3 py-1.5 rounded-lg text-sm font-medium bg-white/5 text-slate-400 hover:bg-white/10 transition flex items-center gap-1.5 disabled:opacity-40 disabled:cursor-not-allowed"
        >
          <span className="w-3 h-3">
            <ExportIcon />
          </span>{" "}
          Export CSV
        </button>
      </div>

      {error && (
        <div
          role="alert"
          className="rounded-xl border border-red-500/30 bg-red-500/10 px-4 py-3 flex items-center justify-between gap-3"
        >
          <p className="text-sm text-red-300">{error}</p>
          <button
            type="button"
            onClick={handleReloadHistory}
            className="shrink-0 rounded-lg bg-white/10 px-3 py-1.5 text-sm text-slate-200 hover:bg-white/15"
          >
            Thử tải lại
          </button>
        </div>
      )}

      <div className="rounded-2xl bg-[#162040] border border-white/5 p-5">
        <p className="text-sm font-semibold text-white mb-4">
          Temperature & Humidity
        </p>
        {loading ? (
          <div className="h-[200px] flex items-center justify-center text-sm text-slate-400">
            Đang tải dữ liệu biểu đồ…
          </div>
        ) : envHistory.length === 0 ? (
          <div className="h-[200px] flex items-center justify-center text-sm text-slate-400">
            Chưa có dữ liệu biểu đồ trong khoảng thời gian này.
          </div>
        ) : (
          <ResponsiveContainer width="100%" height={200}>
            <LineChart
              data={envHistory}
              margin={{ top: 0, right: 0, left: -20, bottom: 0 }}
            >
              <CartesianGrid
                strokeDasharray="3 3"
                stroke="rgba(255,255,255,0.05)"
              />
              <XAxis
                dataKey="time"
                tick={{ fill: "#64748b", fontSize: 10 }}
                axisLine={false}
                tickLine={false}
              />
              <YAxis
                tick={{ fill: "#64748b", fontSize: 10 }}
                axisLine={false}
                tickLine={false}
              />
              <Tooltip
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
                name="Temp °C"
                stroke="#f97316"
                strokeWidth={2}
                dot={false}
              />
              <Line
                type="monotone"
                dataKey="hum"
                name="Humidity %"
                stroke="#22d3ee"
                strokeWidth={2}
                dot={false}
              />
            </LineChart>
          </ResponsiveContainer>
        )}
      </div>

      <div className="rounded-2xl bg-[#162040] border border-white/5 overflow-hidden">
        <div className="px-4 py-3 border-b border-white/5 flex items-center justify-between">
          <p className="text-sm font-semibold text-white">Sensor Logs</p>
          <span className="text-[10px] text-slate-500 mono">
            {loading ? "Loading…" : `${sensorHistory.length} records`}
          </span>
        </div>
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead>
              <tr className="border-b border-white/5 text-left">
                {[
                  "Timestamp",
                  "Temp (°C)",
                  "Humidity (%)",
                  "Light (lux)",
                  "Status",
                ].map((heading) => (
                  <th
                    key={heading}
                    className="px-4 py-3 text-[10px] font-semibold text-slate-500 uppercase tracking-wider"
                  >
                    {heading}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {loading ? (
                <tr>
                  <td
                    colSpan={5}
                    className="px-4 py-8 text-center text-sm text-slate-400"
                  >
                    Đang tải nhật ký cảm biến…
                  </td>
                </tr>
              ) : sensorHistory.length === 0 ? (
                <tr>
                  <td
                    colSpan={5}
                    className="px-4 py-8 text-center text-sm text-slate-400"
                  >
                    Không có bản ghi cảm biến.
                  </td>
                </tr>
              ) : (
                sensorHistory.map((row, index) => (
                  <tr
                    key={`${row.ts || "sensor-log"}-${index}`}
                    className="border-b border-white/5 last:border-0 hover:bg-white/3 transition"
                  >
                    <td className="px-4 py-3 mono text-[11px] text-slate-400 whitespace-nowrap">
                      {formatValue(row.ts)}
                    </td>
                    <td className="px-4 py-3 text-orange-400 font-medium">
                      {formatValue(row.temp)}
                    </td>
                    <td className="px-4 py-3 text-cyan-400 font-medium">
                      {formatValue(row.hum)}
                    </td>
                    <td className="px-4 py-3 text-yellow-400 font-medium">
                      {formatValue(row.light)}
                    </td>
                    <td className="px-4 py-3">
                      <span
                        className={`text-[10px] font-bold px-2 py-0.5 rounded-full ${String(row.status).toLowerCase() === "online" ? "bg-green-500/20 text-green-400" : "bg-yellow-500/20 text-yellow-300"}`}
                      >
                        {formatValue(row.status)}
                      </span>
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}
