import { useEffect, useState } from "react";
import { alertService } from "../services/alertService";
import { deviceService } from "../services/deviceService";

const filters = [
  { label: "Tất cả", value: "all" },
  { label: "Chưa xử lý", value: "active" },
  { label: "Đã xác nhận", value: "acknowledged" },
];

const typeStyles = {
  critical: {
    card: "bg-red-500/10 border-red-500/30",
    icon: "text-red-400",
    badge: "bg-red-500/20 text-red-400",
    symbol: "🔴",
  },
  error: {
    card: "bg-orange-500/10 border-orange-500/30",
    icon: "text-orange-400",
    badge: "bg-orange-500/20 text-orange-400",
    symbol: "🟠",
  },
  warning: {
    card: "bg-yellow-500/10 border-yellow-500/30",
    icon: "text-yellow-400",
    badge: "bg-yellow-500/20 text-yellow-400",
    symbol: "🟡",
  },
  info: {
    card: "bg-cyan-500/10 border-cyan-500/30",
    icon: "text-cyan-400",
    badge: "bg-cyan-500/20 text-cyan-400",
    symbol: "🔵",
  },
};

function formatTimestamp(value) {
  if (!value) return "—";
  const date = new Date(value);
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

export default function AlertsPage({ onAlertsChanged }) {
  const [filter, setFilter] = useState("all");
  const [alerts, setAlerts] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [busyAlertId, setBusyAlertId] = useState(null);
  const [refreshKey, setRefreshKey] = useState(0);

  useEffect(() => {
    let isCurrent = true;

    alertService
      .getAll({ status: filter })
      .then((result) => {
        if (!isCurrent) return;
        if (result?.success === false) {
          throw new Error(
            result.error?.message || "Không thể tải danh sách cảnh báo.",
          );
        }
        const data = Array.isArray(result?.data)
          ? result.data
          : result?.data?.alerts;
        if (!Array.isArray(data)) {
          throw new Error("Dữ liệu cảnh báo trả về không đúng định dạng.");
        }
        setAlerts(data);
      })
      .catch((loadError) => {
        if (!isCurrent) return;
        setError(
          loadError instanceof Error
            ? loadError.message
            : "Đã xảy ra lỗi khi tải cảnh báo.",
        );
        setAlerts([]);
      })
      .finally(() => {
        if (isCurrent) setLoading(false);
      });

    return () => {
      isCurrent = false;
    };
  }, [filter, refreshKey]);

  function handleReloadAlerts() {
    setLoading(true);
    setError("");
    setRefreshKey((current) => current + 1);
  }

  function handleFilterChange(nextFilter) {
    if (nextFilter === filter) return;
    setLoading(true);
    setError("");
    setFilter(nextFilter);
  }

  const updateAcknowledgedAlert = (updatedAlert) => {
    setAlerts((current) => {
      if (filter !== "all" && filter !== "acknowledged") {
        return current.filter((alert) => alert.id !== updatedAlert.id);
      }
      return current.map((alert) =>
        alert.id === updatedAlert.id ? updatedAlert : alert,
      );
    });
  };

  async function acknowledge(alert) {
    setBusyAlertId(alert.id);
    setError("");
    setNotice("");
    try {
      const result = await alertService.acknowledge(alert.id);
      if (result?.success === false) {
        throw new Error(
          result.error?.message || "Không thể xác nhận cảnh báo.",
        );
      }
      const updatedAlert = result?.data || { ...alert, status: "acknowledged" };
      updateAcknowledgedAlert(updatedAlert);
      onAlertsChanged?.();
      setNotice(`Đã xác nhận cảnh báo: ${alert.title}.`);
    } catch (actionError) {
      setError(
        actionError instanceof Error
          ? actionError.message
          : "Không thể xác nhận cảnh báo.",
      );
    } finally {
      setBusyAlertId(null);
    }
  }

  async function acceptRecommendation(alert) {
    const recommendation = alert.recommendation;
    if (!recommendation?.deviceId || !recommendation?.action) return;

    setBusyAlertId(alert.id);
    setError("");
    setNotice("");
    try {
      const commandResult = await deviceService.sendCommand(
        recommendation.deviceId,
        recommendation.action,
        "alert",
      );
      if (commandResult?.success === false) {
        throw new Error(
          commandResult.error?.message || "Không thể thực hiện đề xuất.",
        );
      }

      const acknowledgeResult = await alertService.acknowledge(alert.id);
      if (acknowledgeResult?.success === false) {
        throw new Error(
          acknowledgeResult.error?.message ||
            "Thiết bị đã được điều khiển nhưng chưa xác nhận được cảnh báo.",
        );
      }

      const updatedAlert = acknowledgeResult?.data || {
        ...alert,
        status: "acknowledged",
      };
      updateAcknowledgedAlert(updatedAlert);
      onAlertsChanged?.();
      setNotice(
        commandResult?.data?.message ||
          `Đã thực hiện đề xuất: ${recommendation.label || "Điều khiển thiết bị"}.`,
      );
    } catch (actionError) {
      setError(
        actionError instanceof Error
          ? actionError.message
          : "Không thể thực hiện đề xuất.",
      );
    } finally {
      setBusyAlertId(null);
    }
  }

  const activeCount = alerts.filter(
    (alert) => alert.status === "active",
  ).length;

  return (
    <div className="p-6 space-y-5 max-w-4xl">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-base font-semibold text-white">
            Cảnh báo & đề xuất
          </h2>
          <p className="text-xs text-slate-500 mt-1">
            {loading
              ? "Đang cập nhật…"
              : `${alerts.length} cảnh báo · ${activeCount} chưa xử lý`}
          </p>
        </div>
        <button
          type="button"
          onClick={handleReloadAlerts}
          disabled={loading || busyAlertId !== null}
          className="px-3 py-2 rounded-lg text-sm font-medium bg-white/5 text-slate-300 hover:bg-white/10 transition disabled:opacity-40"
        >
          {loading ? "Đang tải…" : "↻ Tải lại"}
        </button>
      </div>

      <div className="flex flex-wrap gap-2">
        {filters.map((item) => (
          <button
            key={item.value}
            type="button"
            onClick={() => handleFilterChange(item.value)}
            disabled={loading && filter === item.value}
            className={`px-3 py-1.5 rounded-lg text-sm font-medium transition ${filter === item.value ? "bg-cyan-500/20 text-cyan-400 border border-cyan-500/30" : "text-slate-400 hover:text-white hover:bg-white/5"}`}
          >
            {item.label}
          </button>
        ))}
      </div>

      {error && (
        <div
          role="alert"
          className="rounded-xl border border-red-500/30 bg-red-500/10 px-4 py-3 flex items-center justify-between gap-3"
        >
          <p className="text-sm text-red-300">{error}</p>
          <button
            type="button"
            onClick={handleReloadAlerts}
            disabled={loading}
            className="shrink-0 rounded-lg bg-white/10 px-3 py-1.5 text-sm text-slate-200 hover:bg-white/15 disabled:opacity-40"
          >
            Thử tải lại
          </button>
        </div>
      )}

      {notice && (
        <div
          role="status"
          className="rounded-xl border border-green-500/30 bg-green-500/10 px-4 py-3 text-sm text-green-300"
        >
          {notice}
        </div>
      )}

      {loading ? (
        <div className="rounded-2xl border border-white/5 bg-[#162040] py-12 text-center text-sm text-slate-400">
          Đang tải danh sách cảnh báo…
        </div>
      ) : alerts.length === 0 && !error ? (
        <div className="rounded-2xl border border-white/5 bg-[#162040] py-12 text-center">
          <p className="text-sm font-medium text-slate-300">
            Không có cảnh báo nào
          </p>
          <p className="text-xs text-slate-500 mt-1">
            Danh sách sẽ cập nhật khi hệ thống ghi nhận cảnh báo mới.
          </p>
        </div>
      ) : (
        <div className="space-y-3">
          {alerts.map((alert) => {
            const style = typeStyles[alert.type] || typeStyles.info;
            const acknowledged = alert.status === "acknowledged";
            const busy = busyAlertId === alert.id;

            return (
              <article
                key={alert.id}
                className={`rounded-2xl border p-5 ${style.card} ${acknowledged ? "opacity-70" : ""}`}
              >
                <div className="flex items-start justify-between gap-4">
                  <div className="flex min-w-0 items-start gap-3">
                    <span
                      className={`mt-0.5 text-lg ${style.icon}`}
                      aria-hidden="true"
                    >
                      {style.symbol}
                    </span>
                    <div className="min-w-0">
                      <div className="mb-1 flex flex-wrap items-center gap-2">
                        <h3 className="text-sm font-semibold text-white">
                          {alert.title}
                        </h3>
                        <span
                          className={`rounded-full px-2 py-0.5 text-[10px] font-bold mono ${style.badge}`}
                        >
                          {alert.severity || alert.type}
                        </span>
                        <span
                          className={`rounded-full px-2 py-0.5 text-[10px] font-semibold ${acknowledged ? "bg-green-500/15 text-green-400" : "bg-white/10 text-slate-300"}`}
                        >
                          {acknowledged ? "Đã xác nhận" : "Chưa xử lý"}
                        </span>
                      </div>
                      <p className="text-sm leading-relaxed text-slate-300">
                        {alert.message}
                      </p>
                      <div className="mt-2 flex flex-wrap items-center gap-2 text-[10px] mono text-slate-500">
                        <span>{alert.device || "System"}</span>
                        <span>·</span>
                        <span>
                          {formatTimestamp(alert.createdAt || alert.ts)}
                        </span>
                      </div>
                    </div>
                  </div>
                </div>

                {!acknowledged && alert.recommendation && (
                  <div className="ml-8 mt-4 flex flex-wrap gap-2">
                    <button
                      type="button"
                      onClick={() => acceptRecommendation(alert)}
                      disabled={busyAlertId !== null}
                      className="rounded-lg border border-yellow-500/30 bg-yellow-500/20 px-4 py-1.5 text-sm font-medium text-yellow-300 transition hover:bg-yellow-500/30 disabled:cursor-not-allowed disabled:opacity-50"
                    >
                      {busy
                        ? "Đang thực hiện…"
                        : `Đồng ý · ${alert.recommendation.label || "Thực hiện"}`}
                    </button>
                    <button
                      type="button"
                      onClick={() => acknowledge(alert)}
                      disabled={busyAlertId !== null}
                      className="rounded-lg bg-white/5 px-4 py-1.5 text-sm font-medium text-slate-400 transition hover:bg-white/10 disabled:cursor-not-allowed disabled:opacity-50"
                    >
                      Từ chối
                    </button>
                  </div>
                )}

                {!acknowledged && !alert.recommendation && (
                  <div className="ml-8 mt-4">
                    <button
                      type="button"
                      onClick={() => acknowledge(alert)}
                      disabled={busyAlertId !== null}
                      className="rounded-lg bg-white/5 px-4 py-1.5 text-sm font-medium text-slate-300 transition hover:bg-white/10 disabled:cursor-not-allowed disabled:opacity-50"
                    >
                      {busy ? "Đang xác nhận…" : "Đánh dấu đã xem"}
                    </button>
                  </div>
                )}
              </article>
            );
          })}
        </div>
      )}
    </div>
  );
}
