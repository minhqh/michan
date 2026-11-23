const FRESHNESS_LABELS = {
  FRESH: "Mới",
  STALE: "Dữ liệu cũ",
  NO_DATA: "Chưa có dữ liệu",
  UNKNOWN: "Chưa xác định",
  MOCK: "Mô phỏng",
};

const QUALITY_LABELS = {
  VALID: "Hợp lệ",
  MISSING: "Thiếu dữ liệu",
  INVALID: "Không hợp lệ",
  UNKNOWN: "Chưa xác định",
  NOT_APPLICABLE: "Không áp dụng",
  MOCK: "Mô phỏng",
};

const FRESHNESS_STYLES = {
  FRESH: "text-emerald-300 bg-emerald-400/10 border-emerald-400/20",
  STALE: "text-amber-300 bg-amber-400/10 border-amber-400/20",
  NO_DATA: "text-slate-400 bg-white/5 border-white/10",
  UNKNOWN: "text-slate-300 bg-white/5 border-white/10",
  MOCK: "text-cyan-300 bg-cyan-400/10 border-cyan-400/20",
};

function formatDateTime(value) {
  if (!value) return "Chưa có thời điểm đo";
  const date = new Date(value);
  return Number.isNaN(date.getTime())
    ? "Thời điểm không hợp lệ"
    : date.toLocaleString("vi-VN", { hour12: false });
}

function formatValue(value) {
  if (value === null || value === undefined || !Number.isFinite(value)) {
    return "—";
  }
  return value.toLocaleString("vi-VN", { maximumFractionDigits: 2 });
}

function formatUnit(unit) {
  if (unit === "Cel") return "°C";
  if (unit === "%") return "%";
  if (unit === "raw") return "raw";
  if (unit === "state") return "state";
  return unit || "";
}

export default function EnvCard({
  label,
  quantity,
  icon,
  color,
  mockValue,
  mockUnit = "",
  isMock = false,
  description,
}) {
  const value = isMock ? mockValue : quantity?.value;
  const unit = isMock ? mockUnit : quantity?.unit;
  const freshness = isMock ? "MOCK" : quantity?.freshness || "NO_DATA";
  const quality = isMock ? "MOCK" : quantity?.quality || "UNKNOWN";
  const source = quantity?.source;
  const hasValue = value !== null && value !== undefined && Number.isFinite(value);
  const errorSource = quantity?.error?.source;

  return (
    <section className="relative flex min-w-0 flex-col gap-3 overflow-hidden rounded-2xl border border-white/5 bg-[#162040] p-5">
      <div className={`absolute right-0 top-0 h-24 w-24 -translate-y-6 translate-x-6 rounded-full ${color} opacity-10`} />
      <div className="relative flex items-center justify-between gap-2">
        <span className="text-xs font-medium uppercase tracking-wider text-slate-400">
          {label}
        </span>
        <span className={`flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-opacity-20 ${color}`}>
          {icon}
        </span>
      </div>
      <div className="relative flex items-end gap-1">
        <span className="text-3xl font-bold text-white">{formatValue(value)}</span>
        <span className="mb-1 text-sm text-slate-400">{formatUnit(unit)}</span>
      </div>
      <div className="flex flex-wrap items-center gap-2">
        <span className={`rounded-full border px-2 py-1 text-[10px] ${FRESHNESS_STYLES[freshness] || FRESHNESS_STYLES.UNKNOWN}`}>
          {FRESHNESS_LABELS[freshness] || freshness}
        </span>
        <span className="rounded-full border border-white/10 bg-white/5 px-2 py-1 text-[10px] text-slate-300">
          {QUALITY_LABELS[quality] || quality}
        </span>
      </div>
      <div className="space-y-1 border-t border-white/5 pt-3 text-[10px] text-slate-500">
        <p>{description}</p>
        <p>Đo lúc: {formatDateTime(source?.measured_at)}</p>
        {!isMock && source?.received_at && (
          <p>Backend nhận lúc: {formatDateTime(source.received_at)}</p>
        )}
        {source?.event_id && <p className="break-all">Event: {source.event_id}</p>}
        {quantity?.error && (
          <p className="text-amber-300">
            Mẫu mới có lỗi: {quantity.error.reason}
            {errorSource?.measured_at
              ? ` · ${formatDateTime(errorSource.measured_at)}`
              : ""}
          </p>
        )}
        {!isMock && quantity?.freshness_reason === "FUTURE_CLOCK_ANOMALY" && (
          <p className="text-amber-300">Thời gian cảm biến có bất thường trong tương lai.</p>
        )}
        {!hasValue && !quantity?.error && (
          <p className="text-slate-400">Chưa có giá trị hợp lệ để hiển thị.</p>
        )}
        {!isMock && quantity?.quality === "INVALID" && hasValue && (
          <p className="text-amber-300">Đang giữ giá trị gần nhất; mẫu đo mới không hợp lệ.</p>
        )}
      </div>
    </section>
  );
}
