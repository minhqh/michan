import { useEffect, useMemo, useState } from "react";
import { commandHistoryService } from "../services/commandHistoryService";

const initialFilters = {
  range: "all",
  source: "all",
  intent: "all",
  device: "all",
  status: "all",
  search: "",
};

const intentOptions = [
  "TURN_ON_FAN",
  "TURN_OFF_FAN",
  "OPEN_DOOR",
  "CLOSE_DOOR",
  "TURN_ON_LED",
  "TURN_OFF_LED",
  "GET_ENV_STATUS",
  "UNKNOWN",
];

const statusMeta = {
  success: { label: "Thành công", classes: "bg-green-500/20 text-green-400" },
  failed: { label: "Thất bại", classes: "bg-red-500/20 text-red-400" },
  unknown: {
    label: "Không xác định",
    classes: "bg-yellow-500/20 text-yellow-300",
  },
  pending: { label: "Đang xử lý", classes: "bg-blue-500/20 text-blue-300" },
};

function normalizeRow(row, index) {
  const rawConfidence = row.confidence ?? row.conf;
  const confidence =
    rawConfidence == null
      ? null
      : Number(rawConfidence) > 1
        ? Number(rawConfidence) / 100
        : Number(rawConfidence);
  const rawStatus = String(row.status || "pending").toLowerCase();
  const status =
    rawStatus === "success" || rawStatus === "executed"
      ? "success"
      : rawStatus === "failed" || rawStatus === "error"
        ? "failed"
        : rawStatus === "unknown"
          ? "unknown"
          : "pending";

  return {
    id: row.id || `${row.timestamp || row.ts || "command"}-${index}`,
    timestamp: row.timestamp || row.ts || "",
    rawText: row.rawText || row.voice || "—",
    intent: row.intent || "UNKNOWN",
    confidence: Number.isFinite(confidence) ? confidence : null,
    device: row.device || "—",
    source: row.source || "Manual",
    status,
    message: row.message || "",
  };
}

function formatTimestamp(value) {
  if (!value) return "—";
  const normalized =
    typeof value === "string" && /^\d{4}-\d{2}-\d{2} \d{2}:\d{2}/.test(value)
      ? value.replace(" ", "T")
      : value;
  const date = new Date(normalized);
  if (Number.isNaN(date.getTime())) return value;
  return date.toLocaleString("vi-VN", {
    day: "2-digit",
    month: "2-digit",
    year: "numeric",
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
    hour12: false,
  });
}

function escapeCsv(value) {
  const text = String(value ?? "");
  return `"${text.replaceAll('"', '""')}"`;
}

export default function CommandHistoryPage() {
  const [filters, setFilters] = useState(initialFilters);
  const [rows, setRows] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [refreshKey, setRefreshKey] = useState(0);

  useEffect(() => {
    let isCurrent = true;

    commandHistoryService
      .getAll(filters)
      .then((result) => {
        if (!isCurrent) return;
        if (result?.success === false) {
          throw new Error(
            result.error?.message || "Không thể tải lịch sử câu lệnh.",
          );
        }
        const data = Array.isArray(result?.data)
          ? result.data
          : result?.data?.commands;
        if (!Array.isArray(data)) {
          throw new Error("Dữ liệu Command Log không đúng định dạng.");
        }
        setRows(data.map(normalizeRow));
      })
      .catch((loadError) => {
        if (!isCurrent) return;
        setRows([]);
        setError(
          loadError instanceof Error
            ? loadError.message
            : "Đã xảy ra lỗi khi tải Command Log.",
        );
      })
      .finally(() => {
        if (isCurrent) setLoading(false);
      });

    return () => {
      isCurrent = false;
    };
  }, [filters, refreshKey]);

  const summary = useMemo(
    () => ({
      total: rows.length,
      success: rows.filter((row) => row.status === "success").length,
      failed: rows.filter((row) => row.status === "failed").length,
      voice: rows.filter((row) => row.source.toLowerCase() === "voice").length,
    }),
    [rows],
  );

  function updateFilter(key, value) {
    setLoading(true);
    setError("");
    setFilters((current) => ({ ...current, [key]: value }));
  }

  function handleRefresh() {
    setLoading(true);
    setError("");
    setRefreshKey((value) => value + 1);
  }

  function resetFilters() {
    setLoading(true);
    setError("");
    setFilters(initialFilters);
  }

  function exportCsv() {
    if (rows.length === 0) return;
    const header = [
      "Timestamp",
      "Command",
      "Intent",
      "Confidence",
      "Device",
      "Source",
      "Status",
      "Message",
    ];
    const lines = rows.map((row) =>
      [
        row.timestamp,
        row.rawText,
        row.intent,
        row.confidence == null ? "" : `${Math.round(row.confidence * 100)}%`,
        row.device,
        row.source,
        row.status,
        row.message,
      ]
        .map(escapeCsv)
        .join(","),
    );
    const csv = `\uFEFF${header.map(escapeCsv).join(",")}\n${lines.join("\n")}`;
    const url = URL.createObjectURL(
      new Blob([csv], { type: "text/csv;charset=utf-8;" }),
    );
    const anchor = document.createElement("a");
    anchor.href = url;
    anchor.download = `mi-chan-command-log-${new Date().toISOString().slice(0, 10)}.csv`;
    document.body.appendChild(anchor);
    anchor.click();
    anchor.remove();
    URL.revokeObjectURL(url);
  }

  const selectClass =
    "bg-[#162040] border border-white/10 rounded-lg px-3 py-2 text-xs text-slate-300 focus:outline-none focus:border-cyan-500/50";

  return (
    <div className="p-6 space-y-5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 className="text-base font-semibold text-white">Command Log</h2>
          <p className="text-xs text-slate-500 mt-1">
            Lịch sử câu lệnh điều khiển và kết quả thực thi
          </p>
        </div>
        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={handleRefresh}
            disabled={loading}
            className="px-3 py-2 rounded-lg text-xs font-medium bg-white/5 text-slate-300 hover:bg-white/10 disabled:opacity-40"
          >
            {loading ? "Đang tải…" : "↻ Tải lại"}
          </button>
          <button
            type="button"
            onClick={exportCsv}
            disabled={rows.length === 0 || loading}
            className="px-3 py-2 rounded-lg text-xs font-semibold bg-cyan-500 text-[#0f1629] hover:bg-cyan-400 disabled:opacity-40 disabled:cursor-not-allowed"
          >
            ↓ Export CSV
          </button>
        </div>
      </div>

      <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
        {[
          { label: "Tổng bản ghi", value: summary.total, color: "text-white" },
          {
            label: "Thành công",
            value: summary.success,
            color: "text-green-400",
          },
          { label: "Thất bại", value: summary.failed, color: "text-red-400" },
          {
            label: "Từ giọng nói",
            value: summary.voice,
            color: "text-cyan-400",
          },
        ].map((item) => (
          <div
            key={item.label}
            className="rounded-xl bg-[#162040] border border-white/5 p-4"
          >
            <p className="text-[10px] uppercase tracking-wider text-slate-500">
              {item.label}
            </p>
            <p className={`mono text-xl font-bold mt-1 ${item.color}`}>
              {item.value}
            </p>
          </div>
        ))}
      </div>

      <div className="rounded-2xl bg-[#162040] border border-white/5 p-4 space-y-3">
        <input
          type="search"
          value={filters.search}
          onChange={(event) => updateFilter("search", event.target.value)}
          placeholder="Tìm câu lệnh, intent, thiết bị…"
          className="w-full bg-[#0f1629] border border-white/10 rounded-lg px-3 py-2.5 text-sm text-slate-200 placeholder:text-slate-600 focus:outline-none focus:border-cyan-500/50"
        />
        <div className="flex flex-wrap gap-2">
          <select
            aria-label="Khoảng thời gian"
            value={filters.range}
            onChange={(event) => updateFilter("range", event.target.value)}
            className={selectClass}
          >
            <option value="all">Thời gian: Tất cả</option>
            <option value="today">24 giờ gần đây</option>
            <option value="7d">7 ngày gần đây</option>
            <option value="30d">30 ngày gần đây</option>
          </select>
          <select
            aria-label="Nguồn lệnh"
            value={filters.source}
            onChange={(event) => updateFilter("source", event.target.value)}
            className={selectClass}
          >
            <option value="all">Nguồn: Tất cả</option>
            <option value="voice">Voice</option>
            <option value="manual">Manual</option>
            <option value="alert">Alert</option>
            <option value="auto">Auto</option>
          </select>
          <select
            aria-label="Ý định"
            value={filters.intent}
            onChange={(event) => updateFilter("intent", event.target.value)}
            className={selectClass}
          >
            <option value="all">Intent: Tất cả</option>
            {intentOptions.map((intent) => (
              <option key={intent} value={intent}>
                {intent}
              </option>
            ))}
          </select>
          <select
            aria-label="Thiết bị"
            value={filters.device}
            onChange={(event) => updateFilter("device", event.target.value)}
            className={selectClass}
          >
            <option value="all">Thiết bị: Tất cả</option>
            <option value="fan">Mini Fan</option>
            <option value="door">Smart Door</option>
            <option value="warning_led">Warning LED</option>
            <option value="environment">Môi trường</option>
          </select>
          <select
            aria-label="Trạng thái"
            value={filters.status}
            onChange={(event) => updateFilter("status", event.target.value)}
            className={selectClass}
          >
            <option value="all">Trạng thái: Tất cả</option>
            <option value="success">Thành công</option>
            <option value="failed">Thất bại</option>
            <option value="unknown">Không xác định</option>
            <option value="pending">Đang xử lý</option>
          </select>
          <button
            type="button"
            onClick={resetFilters}
            className="px-3 py-2 rounded-lg text-xs text-slate-400 hover:text-white hover:bg-white/5"
          >
            Xóa bộ lọc
          </button>
        </div>
      </div>

      {error && (
        <div
          role="alert"
          className="rounded-xl border border-red-500/30 bg-red-500/10 px-4 py-3 flex items-center justify-between gap-3"
        >
          <p className="text-sm text-red-300">{error}</p>
          <button
            type="button"
            onClick={handleRefresh}
            className="text-xs text-red-200 underline"
          >
            Thử lại
          </button>
        </div>
      )}

      <div className="rounded-2xl bg-[#162040] border border-white/5 overflow-hidden">
        <div className="overflow-x-auto">
          <table className="w-full min-w-[900px] text-sm">
            <thead>
              <tr className="border-b border-white/5 text-left">
                {[
                  "Thời gian",
                  "Câu lệnh",
                  "Intent",
                  "Conf.",
                  "Thiết bị",
                  "Nguồn",
                  "Trạng thái",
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
                    colSpan={7}
                    className="px-4 py-12 text-center text-sm text-slate-400"
                  >
                    Đang tải lịch sử câu lệnh…
                  </td>
                </tr>
              ) : rows.length === 0 ? (
                <tr>
                  <td
                    colSpan={7}
                    className="px-4 py-12 text-center text-sm text-slate-400"
                  >
                    Không tìm thấy bản ghi phù hợp với bộ lọc.
                  </td>
                </tr>
              ) : (
                rows.map((row) => {
                  const meta = statusMeta[row.status] || statusMeta.pending;
                  return (
                    <tr
                      key={row.id}
                      className="border-b border-white/5 last:border-0 hover:bg-white/[0.03] transition"
                    >
                      <td className="px-4 py-3 mono text-[10px] text-slate-500 whitespace-nowrap">
                        {formatTimestamp(row.timestamp)}
                      </td>
                      <td
                        className="px-4 py-3 text-slate-300 max-w-[220px] truncate italic text-xs"
                        title={row.rawText}
                      >
                        “{row.rawText}”
                      </td>
                      <td className="px-4 py-3 mono text-cyan-400 text-[11px] font-medium whitespace-nowrap">
                        {row.intent}
                      </td>
                      <td className="px-4 py-3 mono text-[11px] text-slate-400">
                        {row.confidence == null
                          ? "—"
                          : `${Math.round(row.confidence * 100)}%`}
                      </td>
                      <td className="px-4 py-3 text-slate-300 text-xs">
                        {row.device}
                      </td>
                      <td className="px-4 py-3">
                        <span
                          className={`text-[10px] px-2 py-0.5 rounded-full font-medium ${row.source.toLowerCase() === "voice" ? "bg-cyan-500/20 text-cyan-400" : row.source.toLowerCase() === "alert" ? "bg-yellow-500/20 text-yellow-300" : "bg-slate-700 text-slate-300"}`}
                        >
                          {row.source}
                        </span>
                      </td>
                      <td className="px-4 py-3">
                        <span
                          className={`text-[10px] px-2 py-0.5 rounded-full font-bold ${meta.classes}`}
                        >
                          {meta.label}
                        </span>
                      </td>
                    </tr>
                  );
                })
              )}
            </tbody>
          </table>
        </div>
        <div className="px-4 py-3 border-t border-white/5 text-[10px] text-slate-500">
          {loading ? "Đang đồng bộ dữ liệu…" : `${rows.length} bản ghi phù hợp`}
        </div>
      </div>
    </div>
  );
}
