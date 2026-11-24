const STATE_LABELS = {
  ON: "ĐANG BẬT",
  OFF: "ĐANG TẮT",
  OPEN: "ĐANG MỞ",
  CLOSED: "ĐANG ĐÓNG",
  UNKNOWN: "CHƯA XÁC ĐỊNH",
};

const LED_ALERT_LABELS = {
  ACTIVE: "CẢNH BÁO ĐANG KÍCH HOẠT",
  INACTIVE: "KHÔNG CÓ CẢNH BÁO",
  UNKNOWN: "CHƯA XÁC ĐỊNH CẢNH BÁO",
};

const STATE_STYLES = {
  ON: "text-cyan-300 border-cyan-500/30 bg-cyan-500/10",
  OPEN: "text-cyan-300 border-cyan-500/30 bg-cyan-500/10",
  OFF: "text-slate-300 border-white/10 bg-white/5",
  CLOSED: "text-slate-300 border-white/10 bg-white/5",
  UNKNOWN: "text-amber-300 border-amber-400/20 bg-amber-400/10",
};

function formatDateTime(value) {
  if (!value) return "Chưa có trạng thái xác nhận";
  const date = new Date(value);
  return Number.isNaN(date.getTime())
    ? "Thời điểm không hợp lệ"
    : date.toLocaleString("vi-VN", { hour12: false });
}

export default function DeviceBadge({ device, gateway }) {
  const state = device.confirmed_state || device.status?.toUpperCase() || "UNKNOWN";
  const statusStyle = STATE_STYLES[state] || STATE_STYLES.UNKNOWN;
  const ledAlert = device.led_alert;
  const isMock = device.__mock === true;

  return (
    <article className="rounded-xl border border-white/10 bg-white/[0.025] p-4">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <p className="font-medium text-slate-100">{device.name || device.device_id || device.deviceId}</p>
          <p className="mt-1 text-[10px] uppercase tracking-wider text-slate-500">
            {device.type || "DEVICE"} · ID: {device.device_id || device.deviceId}
          </p>
        </div>
        <span className={`rounded-full border px-2 py-1 text-[10px] font-semibold ${statusStyle}`}>
          {STATE_LABELS[state] || state}
        </span>
      </div>

      <div className="mt-3 grid gap-1 text-[10px] text-slate-500 sm:grid-cols-2">
        <p>Trạng thái xác nhận lúc: {formatDateTime(device.last_updated || device.lastUpdated)}</p>
        <p>
          Gateway: {isMock ? "Dữ liệu mô phỏng" : gateway?.connection?.status || "Không rõ"}
        </p>
        {!isMock && device.last_updated_source && (
          <p>Nguồn cập nhật: {device.last_updated_source}</p>
        )}
        {!isMock && device.manual_override_until && (
          <p>Khóa điều khiển thủ công đến: {formatDateTime(device.manual_override_until)}</p>
        )}
      </div>

      {!isMock && device.type === "LED" && ledAlert && (
        <div className={`mt-3 rounded-lg border px-3 py-2 text-[10px] ${ledAlert.state === "ACTIVE" ? "border-red-400/20 bg-red-400/10 text-red-200" : ledAlert.state === "INACTIVE" ? "border-emerald-400/20 bg-emerald-400/10 text-emerald-200" : "border-amber-400/20 bg-amber-400/10 text-amber-200"}`}>
          <p className="font-semibold">{LED_ALERT_LABELS[ledAlert.state] || ledAlert.state}</p>
          {Array.isArray(ledAlert.reasons) && ledAlert.reasons.length > 0 && (
            <p className="mt-1">Nguyên nhân: {ledAlert.reasons.join(", ")}</p>
          )}
          {ledAlert.observed_at && <p className="mt-1">Quan sát lúc: {formatDateTime(ledAlert.observed_at)}</p>}
          <p className="mt-1">Đây là trạng thái overlay an toàn, độc lập với ON/OFF của LED.</p>
        </div>
      )}
    </article>
  );
}
