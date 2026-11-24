import { useEffect, useMemo, useState } from "react";
import { commandHistoryService } from "../services/commandHistoryService";
import { isDeviceCommandsApiEnabled } from "../api/client";
import { useRealtimeInvalidation } from "../hooks/useRealtimeInvalidation";

const PAGE_SIZE = 20;

const STATUS_META = {
  PENDING: { label: "Đang xử lý", classes: "bg-blue-500/15 text-blue-300" },
  SUCCEEDED: { label: "Thành công", classes: "bg-emerald-500/15 text-emerald-300" },
  FAILED: { label: "Thất bại", classes: "bg-red-500/15 text-red-300" },
  REJECTED: { label: "Bị từ chối", classes: "bg-rose-500/15 text-rose-300" },
  UNKNOWN: { label: "Chưa xác định", classes: "bg-amber-500/15 text-amber-200" },
};

const SOURCE_LABELS = {
  UI_BUTTON: "Nút thiết bị",
  VOICE: "Voice",
  HW_BUTTON: "Nút phần cứng",
  SUGGESTION_CONFIRM: "Xác nhận gợi ý",
  TEMP_RULE: "Luật nhiệt độ",
  RECOMMENDER: "Bộ đề xuất",
  SECURITY: "An ninh",
  OFFLINE_RULE: "Luật offline",
};

const DEVICE_LABELS = {
  "fan-01": "Mini Fan",
  "servo-01": "Smart Door / Servo",
  "led-01": "Warning LED",
};

const INTENT_LABELS = {
  TURN_ON_FAN: "Bật quạt",
  TURN_OFF_FAN: "Tắt quạt",
  TURN_ON_LIGHT: "Bật đèn cảnh báo",
  TURN_OFF_LIGHT: "Tắt đèn cảnh báo",
  OPEN_DOOR: "Mở cửa",
  CLOSE_DOOR: "Đóng cửa",
};

function toQueryWindow(range) {
  const end = new Date();
  const durationMs = range === "7d" ? 7 * 24 * 60 * 60 * 1000 : 24 * 60 * 60 * 1000;
  const start = new Date(end.getTime() - durationMs);
  return { from: start.toISOString(), to: end.toISOString() };
}

function formatTimestamp(value) {
  if (!value) return "—";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return String(value);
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

function humanCommand(row) {
  return row.raw_text || INTENT_LABELS[row.intent] || `${row.requested_state || "Lệnh"} · ${row.device_id}`;
}

function sourceLabel(source) {
  return SOURCE_LABELS[source] || source || "Không rõ";
}

function errorMessage(error) {
  if (error?.status === 403 || error?.code === "FORBIDDEN") {
    return "Tài khoản hiện tại không có quyền xem danh sách Command Log. Backend chỉ cấp endpoint lịch sử cho ADMIN.";
  }
  if (error?.status === 401) {
    return "Phiên đăng nhập đã hết hạn. Vui lòng đăng nhập lại.";
  }
  if (error?.code === "COMMAND_LOG_API_DISABLED" || error?.code === "API_FEATURE_NOT_INTEGRATED") {
    return "Command Log API chưa được bật. Kiểm tra VITE_COMMANDS_API_ENABLED=true trong .env.local và khởi động lại Vite.";
  }
  return error?.message || "Không thể tải lịch sử câu lệnh.";
}

function escapeCsv(value) {
  return `"${String(value ?? "").replaceAll('"', '""')}"`;
}

export default function CommandHistoryPage({ currentUser }) {
  const isAdmin = String(currentUser?.role || "").toUpperCase() === "ADMIN";
  const [filters, setFilters] = useState({ range: "24h", deviceId: "all", status: "all" });
  const [search, setSearch] = useState("");
  const [offset, setOffset] = useState(0);
  const [reloadKey, setReloadKey] = useState(0);
  const [result, setResult] = useState({ items: [], total: 0, limit: PAGE_SIZE, offset: 0 });
  const [loading, setLoading] = useState(isAdmin && isDeviceCommandsApiEnabled);
  const [error, setError] = useState("");

  useRealtimeInvalidation(["command.updated"], () => {
    if (!isAdmin || !isDeviceCommandsApiEnabled) return;
    setLoading(true);
    setError("");
    setReloadKey((value) => value + 1);
  });

  useEffect(() => {
    if (!isAdmin || !isDeviceCommandsApiEnabled) return undefined;

    const controller = new AbortController();
    let active = true;

    const windowRange = toQueryWindow(filters.range);
    const query = {
      ...windowRange,
      limit: PAGE_SIZE,
      offset,
    };
    if (filters.deviceId !== "all") query.device_id = filters.deviceId;
    if (filters.status !== "all") query.status = filters.status;

    commandHistoryService
      .getAll(query, { signal: controller.signal })
      .then((response) => {
        if (!active) return;
        setResult(response);
      })
      .catch((loadError) => {
        if (!active || loadError?.code === "REQUEST_ABORTED") return;
        setError(errorMessage(loadError));
        setResult({ items: [], total: 0, limit: PAGE_SIZE, offset });
      })
      .finally(() => {
        if (active) setLoading(false);
      });

    return () => {
      active = false;
      controller.abort();
    };
  }, [isAdmin, filters, offset, reloadKey]);

  const visibleRows = useMemo(() => {
    const needle = search.trim().toLocaleLowerCase("vi");
    if (!needle) return result.items;
    return result.items.filter((row) => [
      row.cmd_id,
      row.device_id,
      row.intent,
      row.requested_state,
      row.raw_text,
      row.error_code,
      row.command_source,
    ].some((value) => String(value ?? "").toLocaleLowerCase("vi").includes(needle)));
  }, [result.items, search]);

  const currentPage = result.total === 0 ? 0 : Math.floor(offset / PAGE_SIZE) + 1;
  const pageCount = Math.max(1, Math.ceil(result.total / PAGE_SIZE));
  const canGoBack = offset > 0;
  const canGoForward = offset + result.items.length < result.total;

  function changeFilter(key, value) {
    setLoading(true);
    setError("");
    setFilters((current) => ({ ...current, [key]: value }));
    setOffset(0);
  }

  function refresh() {
    setLoading(true);
    setError("");
    setReloadKey((value) => value + 1);
  }

  function resetFilters() {
    setLoading(true);
    setError("");
    setFilters({ range: "24h", deviceId: "all", status: "all" });
    setOffset(0);
    setSearch("");
  }

  function changePage(nextOffset) {
    setLoading(true);
    setError("");
    setOffset(nextOffset);
  }

  function exportCsv() {
    if (visibleRows.length === 0) return;
    const header = ["created_at", "cmd_id", "device_id", "intent", "requested_state", "confidence_score", "executed_status", "command_source", "error_code"];
    const lines = visibleRows.map((row) => header.map((key) => escapeCsv(row[key])).join(","));
    const csv = `\uFEFF${header.map(escapeCsv).join(",")}\n${lines.join("\n")}`;
    const url = URL.createObjectURL(new Blob([csv], { type: "text/csv;charset=utf-8;" }));
    const anchor = document.createElement("a");
    anchor.href = url;
    anchor.download = `mi-chan-command-log-page-${currentPage}-${new Date().toISOString().slice(0, 10)}.csv`;
    document.body.appendChild(anchor);
    anchor.click();
    anchor.remove();
    URL.revokeObjectURL(url);
  }

  const selectClass = "rounded-lg border border-white/10 bg-[#0f1629] px-3 py-2 text-xs text-slate-300 outline-none focus:border-cyan-500/50";

  if (!isAdmin) {
    return (
      <section className="space-y-4 p-6">
        <div>
          <h2 className="text-base font-semibold text-white">Command Log</h2>
          <p className="mt-1 text-xs text-slate-500">Lịch sử lệnh điều khiển được lưu bởi Backend</p>
        </div>
        <div className="rounded-2xl border border-amber-400/20 bg-amber-400/10 p-5">
          <p className="text-sm font-semibold text-amber-100">Chức năng này yêu cầu quyền ADMIN</p>
          <p className="mt-2 max-w-3xl text-xs leading-6 text-amber-100/80">
            Backend v1.0.0 giới hạn GET /api/v1/command-logs cho ADMIN. Tài khoản HOME_USER vẫn có thể điều khiển thiết bị và đọc kết quả của command do chính mình tạo, nhưng không được truy vấn toàn bộ lịch sử. FE giữ nguyên giới hạn quyền này và không dùng dữ liệu giả để thay thế.
          </p>
          <p className="mt-3 text-[11px] text-amber-200/70">Vai trò hiện tại: {currentUser?.role || "Không xác định"}</p>
        </div>
      </section>
    );
  }

  if (!isDeviceCommandsApiEnabled) {
    return (
      <section className="space-y-4 p-6">
        <h2 className="text-base font-semibold text-white">Command Log</h2>
        <div role="alert" className="rounded-xl border border-amber-400/20 bg-amber-400/10 px-4 py-3 text-sm text-amber-100">
          Command Log API chưa được bật. Đặt VITE_COMMANDS_API_ENABLED=true trong .env.local rồi khởi động lại Vite.
        </div>
      </section>
    );
  }

  return (
    <section className="space-y-5 p-6">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 className="text-base font-semibold text-white">Command Log</h2>
          <p className="mt-1 text-xs text-slate-500">Lịch sử lệnh và trạng thái thực thi lấy trực tiếp từ Backend</p>
        </div>
        <div className="flex items-center gap-2">
          <button type="button" onClick={refresh} disabled={loading} className="rounded-lg bg-white/5 px-3 py-2 text-xs font-medium text-slate-300 hover:bg-white/10 disabled:opacity-40">
            {loading ? "Đang tải…" : "↻ Tải lại"}
          </button>
          <button type="button" onClick={exportCsv} disabled={visibleRows.length === 0 || loading} className="rounded-lg bg-cyan-500 px-3 py-2 text-xs font-semibold text-[#0f1629] hover:bg-cyan-400 disabled:cursor-not-allowed disabled:opacity-40">
            ↓ Export trang này CSV
          </button>
        </div>
      </div>

      <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
        <div className="rounded-xl border border-white/5 bg-[#162040] p-4">
          <p className="text-[10px] uppercase tracking-wider text-slate-500">Tổng bản ghi theo bộ lọc</p>
          <p className="mono mt-1 text-xl font-bold text-white">{result.total}</p>
        </div>
        <div className="rounded-xl border border-white/5 bg-[#162040] p-4">
          <p className="text-[10px] uppercase tracking-wider text-slate-500">Bản ghi trang hiện tại</p>
          <p className="mono mt-1 text-xl font-bold text-cyan-300">{result.items.length}</p>
        </div>
        <div className="rounded-xl border border-white/5 bg-[#162040] p-4">
          <p className="text-[10px] uppercase tracking-wider text-slate-500">Trang</p>
          <p className="mono mt-1 text-xl font-bold text-white">{currentPage} / {pageCount}</p>
        </div>
      </div>

      <div className="space-y-3 rounded-2xl border border-white/5 bg-[#162040] p-4">
        <div className="flex flex-wrap gap-2">
          <select aria-label="Khoảng thời gian" value={filters.range} onChange={(event) => changeFilter("range", event.target.value)} className={selectClass}>
            <option value="24h">24 giờ gần đây</option>
            <option value="7d">7 ngày gần đây</option>
          </select>
          <select aria-label="Thiết bị" value={filters.deviceId} onChange={(event) => changeFilter("deviceId", event.target.value)} className={selectClass}>
            <option value="all">Tất cả thiết bị</option>
            <option value="fan-01">Mini Fan (fan-01)</option>
            <option value="servo-01">Smart Door / Servo (servo-01)</option>
            <option value="led-01">Warning LED (led-01)</option>
          </select>
          <select aria-label="Trạng thái" value={filters.status} onChange={(event) => changeFilter("status", event.target.value)} className={selectClass}>
            <option value="all">Tất cả trạng thái</option>
            <option value="PENDING">Đang xử lý</option>
            <option value="SUCCEEDED">Thành công</option>
            <option value="FAILED">Thất bại</option>
            <option value="REJECTED">Bị từ chối</option>
            <option value="UNKNOWN">Chưa xác định</option>
          </select>
          <button type="button" onClick={resetFilters} className="rounded-lg px-3 py-2 text-xs text-slate-400 hover:bg-white/5 hover:text-white">
            Xóa bộ lọc
          </button>
        </div>
        <input type="search" value={search} onChange={(event) => setSearch(event.target.value)} placeholder="Tìm trong trang hiện tại: command ID, intent, thiết bị…" className="w-full rounded-lg border border-white/10 bg-[#0f1629] px-3 py-2.5 text-sm text-slate-200 outline-none placeholder:text-slate-600 focus:border-cyan-500/50" />
        <p className="text-[10px] text-slate-500">Backend hỗ trợ lọc theo khoảng thời gian, device_id và executed_status. Tìm kiếm văn bản được áp dụng trên trang đã tải, không giả lập bộ lọc toàn bộ lịch sử.</p>
      </div>

      {error && (
        <div role="alert" className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-red-500/30 bg-red-500/10 px-4 py-3">
          <p className="text-sm text-red-200">{error}</p>
          <button type="button" onClick={refresh} className="text-xs text-red-200 underline">Thử lại</button>
        </div>
      )}

      <div className="overflow-hidden rounded-2xl border border-white/5 bg-[#162040]">
        <div className="overflow-x-auto">
          <table className="w-full min-w-[1040px] text-sm">
            <thead>
              <tr className="border-b border-white/5 text-left">
                {["Thời gian tạo", "Câu lệnh", "Intent", "Conf.", "Thiết bị", "Nguồn", "Trạng thái", "Mã lỗi"].map((heading) => (
                  <th key={heading} className="px-4 py-3 text-[10px] font-semibold uppercase tracking-wider text-slate-500">{heading}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {loading ? (
                <tr><td colSpan={8} className="px-4 py-12 text-center text-sm text-slate-400">Đang tải lịch sử câu lệnh…</td></tr>
              ) : visibleRows.length === 0 ? (
                <tr><td colSpan={8} className="px-4 py-12 text-center text-sm text-slate-400">{result.items.length === 0 ? "Không có bản ghi trong khoảng thời gian/bộ lọc đã chọn." : "Không tìm thấy bản ghi trên trang hiện tại."}</td></tr>
              ) : visibleRows.map((row) => {
                const meta = STATUS_META[row.executed_status] || STATUS_META.UNKNOWN;
                return (
                  <tr key={row.cmd_id} className="border-b border-white/5 last:border-0 hover:bg-white/[0.03]">
                    <td className="whitespace-nowrap px-4 py-3 text-[10px] text-slate-400">{formatTimestamp(row.created_at)}</td>
                    <td className="max-w-[240px] px-4 py-3 text-xs text-slate-200" title={row.cmd_id}>
                      <div className="truncate">{humanCommand(row)}</div>
                      <div className="mt-1 truncate font-mono text-[9px] text-slate-600">{row.cmd_id}</div>
                    </td>
                    <td className="whitespace-nowrap px-4 py-3 font-mono text-[10px] text-cyan-300">{row.intent}</td>
                    <td className="px-4 py-3 font-mono text-[10px] text-slate-400">{row.confidence_score == null ? "—" : `${Math.round(Number(row.confidence_score) * 100)}%`}</td>
                    <td className="px-4 py-3 text-xs text-slate-300">{DEVICE_LABELS[row.device_id] || row.device_id}</td>
                    <td className="px-4 py-3 text-xs text-slate-400">{sourceLabel(row.command_source)}</td>
                    <td className="px-4 py-3"><span className={`whitespace-nowrap rounded-full px-2 py-1 text-[10px] font-semibold ${meta.classes}`}>{meta.label}</span></td>
                    <td className="px-4 py-3 font-mono text-[10px] text-amber-200">{row.error_code || "—"}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
        <div className="flex flex-wrap items-center justify-between gap-3 border-t border-white/5 px-4 py-3">
          <p className="text-[10px] text-slate-500">{loading ? "Đang đồng bộ…" : `Hiển thị ${result.items.length ? offset + 1 : 0}–${offset + result.items.length} / ${result.total} bản ghi · Backend sắp xếp mới nhất trước`}</p>
          <div className="flex items-center gap-2">
            <button type="button" disabled={!canGoBack || loading} onClick={() => changePage(Math.max(0, offset - PAGE_SIZE))} className="rounded-lg border border-white/10 px-3 py-1.5 text-xs text-slate-300 hover:bg-white/5 disabled:opacity-30">← Trước</button>
            <button type="button" disabled={!canGoForward || loading} onClick={() => changePage(offset + PAGE_SIZE)} className="rounded-lg border border-white/10 px-3 py-1.5 text-xs text-slate-300 hover:bg-white/5 disabled:opacity-30">Sau →</button>
          </div>
        </div>
      </div>
    </section>
  );
}
