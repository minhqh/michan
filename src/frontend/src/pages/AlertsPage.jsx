import { useEffect, useMemo, useRef, useState } from "react";
import {
  ApiError,
  isAlertsSuggestionsApiEnabled,
  isDeviceCommandsApiEnabled,
  isMockApiEnabled,
} from "../api/client";
import {
  getLocalPreferences,
  LOCAL_PREFERENCES_UPDATED_EVENT,
} from "../services/localPreferencesService";
import { alertService } from "../services/alertService";
import { suggestionService } from "../services/suggestionService";
import { commandService } from "../services/commandService";

const PAGE_SIZE = 20;
const MAX_COMMAND_POLL_ATTEMPTS = 5;
const COMMAND_POLL_INTERVAL_MS = 4000;

const ALERT_STATUS_OPTIONS = [
  { label: "Đang hoạt động", value: "ACTIVE" },
  { label: "Đã giải quyết", value: "RESOLVED" },
];

const SUGGESTION_STATUS_OPTIONS = [
  { label: "Đang chờ", value: "PENDING" },
  { label: "Đã xác nhận", value: "CONFIRMED" },
  { label: "Đã từ chối", value: "DECLINED" },
  { label: "Đã hết hạn", value: "EXPIRED" },
  { label: "Tự động gửi", value: "AUTO_DISPATCHED" },
  { label: "Đã bỏ qua", value: "SKIPPED" },
];

const ALERT_KIND_META = {
  SECURITY: {
    label: "Sự kiện an ninh",
    description: "Backend ghi nhận một sự kiện an ninh.",
    symbol: "🛡️",
    classes: "border-red-500/30 bg-red-500/10",
    badge: "bg-red-500/15 text-red-300",
  },
  GATEWAY_OFFLINE: {
    label: "Gateway mất kết nối",
    description: "Backend ghi nhận Gateway không còn kết nối.",
    symbol: "📡",
    classes: "border-orange-500/30 bg-orange-500/10",
    badge: "bg-orange-500/15 text-orange-300",
  },
  SENSOR_FAULT: {
    label: "Lỗi cảm biến",
    description: "Backend ghi nhận lỗi từ nguồn cảm biến.",
    symbol: "⚠️",
    classes: "border-yellow-500/30 bg-yellow-500/10",
    badge: "bg-yellow-500/15 text-yellow-300",
  },
};

const SUGGESTION_STATUS_META = {
  PENDING: { label: "Đang chờ", classes: "bg-yellow-500/15 text-yellow-300" },
  CONFIRMED: { label: "Đã xác nhận", classes: "bg-cyan-500/15 text-cyan-300" },
  DECLINED: { label: "Đã từ chối", classes: "bg-slate-500/20 text-slate-300" },
  EXPIRED: { label: "Đã hết hạn", classes: "bg-orange-500/15 text-orange-300" },
  AUTO_DISPATCHED: {
    label: "Tự động gửi",
    classes: "bg-blue-500/15 text-blue-300",
  },
  SKIPPED: { label: "Đã bỏ qua", classes: "bg-slate-500/20 text-slate-400" },
};

const COMMAND_STATUS_META = {
  PENDING: { label: "Đang xử lý", classes: "bg-yellow-500/15 text-yellow-300" },
  SUCCEEDED: {
    label: "Thực thi thành công",
    classes: "bg-green-500/15 text-green-300",
  },
  FAILED: { label: "Thực thi thất bại", classes: "bg-red-500/15 text-red-300" },
  REJECTED: {
    label: "Backend từ chối",
    classes: "bg-orange-500/15 text-orange-300",
  },
  UNKNOWN: {
    label: "Chưa xác định",
    classes: "bg-slate-500/20 text-slate-300",
  },
};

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

function formatIntent(intent) {
  const labels = {
    TURN_ON_FAN: "Bật quạt",
    TURN_OFF_FAN: "Tắt quạt",
    TURN_ON_LIGHT: "Bật đèn",
    TURN_OFF_LIGHT: "Tắt đèn",
    OPEN_DOOR: "Mở cửa",
    CLOSE_DOOR: "Đóng cửa",
  };
  return labels[intent] || intent || "Hành động chưa xác định";
}

function formatSource(source) {
  if (source === "TEMP_RULE") return "Quy tắc nhiệt độ";
  if (source === "RECOMMENDER") return "Mi-chan đề xuất";
  return source || "Nguồn không xác định";
}

function getErrorMessage(error, fallback) {
  const message = error instanceof Error ? error.message : fallback;
  const retryAfter =
    error instanceof ApiError && error.retryAfter
      ? ` Có thể thử lại sau ${error.retryAfter} giây.`
      : "";
  const requestId =
    error instanceof ApiError && error.requestId
      ? ` (request_id: ${error.requestId})`
      : "";
  return `${message || fallback}${retryAfter}${requestId}`;
}

function normalizeAlertList(result, requestedStatus, offset) {
  if (result?.success === false) {
    throw new Error(result.error?.message || "Không thể tải cảnh báo.");
  }

  const legacyItems = Array.isArray(result?.data)
    ? result.data
    : Array.isArray(result?.data?.alerts)
      ? result.data.alerts
      : null;
  const items = Array.isArray(result?.items) ? result.items : legacyItems;

  if (!Array.isArray(items)) {
    throw new Error("Backend trả về danh sách cảnh báo không đúng định dạng.");
  }

  const normalizedItems = items.map((item, index) => {
    if (item?.alert_id) return item;
    return {
      alert_id: item?.id || `legacy-alert-${index}`,
      kind: item?.kind || "LEGACY",
      source_id: item?.source_id || item?.device || "—",
      status:
        item?.status === "acknowledged" || item?.status === "RESOLVED"
          ? "RESOLVED"
          : "ACTIVE",
      created_at: item?.created_at || item?.createdAt || item?.ts || null,
      resolved_at: item?.resolved_at || item?.acknowledgedAt || null,
      version: Number.isInteger(item?.version) ? item.version : 1,
      legacy_title: item?.title || null,
      legacy_message: item?.message || null,
    };
  });

  return {
    items: normalizedItems,
    total: Number.isInteger(result?.total)
      ? result.total
      : normalizedItems.length,
    limit: Number.isInteger(result?.limit) ? result.limit : PAGE_SIZE,
    offset: Number.isInteger(result?.offset) ? result.offset : offset,
    alarm_output: result?.alarm_output || null,
    requested_status: requestedStatus,
  };
}

function normalizeSuggestionList(result, offset) {
  if (!Array.isArray(result?.items) || !Number.isInteger(result?.total)) {
    throw new Error("Backend trả về danh sách đề xuất không đúng định dạng.");
  }
  return {
    items: result.items,
    total: result.total,
    limit: Number.isInteger(result.limit) ? result.limit : PAGE_SIZE,
    offset: Number.isInteger(result.offset) ? result.offset : offset,
  };
}

function getAlertMeta(alert) {
  return (
    ALERT_KIND_META[alert.kind] || {
      label: alert.legacy_title || "Cảnh báo",
      description: alert.legacy_message || "Cảnh báo từ dữ liệu mô phỏng.",
      symbol: "🔔",
      classes: "border-cyan-500/25 bg-cyan-500/10",
      badge: "bg-cyan-500/15 text-cyan-300",
    }
  );
}

function isAlertHiddenByPreferences(alert, notifications) {
  if (alert.kind === "SECURITY" && !notifications.securityEvents) return true;
  if (alert.kind === "GATEWAY_OFFLINE" && !notifications.deviceOffline)
    return true;
  return false;
}

function getSuggestionActions(suggestion) {
  const actions = suggestion?.recommendation?.actions;
  if (Array.isArray(actions) && actions.length > 0) return actions;
  if (suggestion?.device_id || suggestion?.intent) {
    return [
      {
        device_id: suggestion.device_id || "—",
        intent: suggestion.intent || null,
        action_key: null,
      },
    ];
  }
  return [];
}

function getCommandRows(suggestion) {
  if (Array.isArray(suggestion?.commands) && suggestion.commands.length > 0) {
    return suggestion.commands;
  }
  if (suggestion?.cmd_id) {
    return [
      { device_id: suggestion.device_id || "—", cmd_id: suggestion.cmd_id },
    ];
  }
  return [];
}

function Pagination({ total, offset, limit, onPrevious, onNext, disabled }) {
  if (total <= limit) return null;
  const page = Math.floor(offset / limit) + 1;
  const pageCount = Math.max(1, Math.ceil(total / limit));
  return (
    <div className="flex flex-wrap items-center justify-between gap-3 border-t border-white/5 pt-4">
      <p className="text-xs text-slate-500">
        Trang {page}/{pageCount} · {total.toLocaleString("vi-VN")} bản ghi
      </p>
      <div className="flex gap-2">
        <button
          type="button"
          onClick={onPrevious}
          disabled={disabled || offset === 0}
          className="rounded-lg border border-white/10 px-3 py-1.5 text-xs text-slate-300 hover:bg-white/5 disabled:cursor-not-allowed disabled:opacity-40"
        >
          Trước
        </button>
        <button
          type="button"
          onClick={onNext}
          disabled={disabled || offset + limit >= total}
          className="rounded-lg border border-white/10 px-3 py-1.5 text-xs text-slate-300 hover:bg-white/5 disabled:cursor-not-allowed disabled:opacity-40"
        >
          Tiếp
        </button>
      </div>
    </div>
  );
}

export default function AlertsPage({ onAlertsChanged }) {
  const [activeSection, setActiveSection] = useState("alerts");
  const [alertStatus, setAlertStatus] = useState("ACTIVE");
  const [alertOffset, setAlertOffset] = useState(0);
  const [alertList, setAlertList] = useState({
    items: [],
    total: 0,
    limit: PAGE_SIZE,
    offset: 0,
    alarm_output: null,
  });
  const [alertsLoading, setAlertsLoading] = useState(true);
  const [alertsError, setAlertsError] = useState("");

  const [suggestionStatus, setSuggestionStatus] = useState("PENDING");
  const [suggestionOffset, setSuggestionOffset] = useState(0);
  const [suggestionList, setSuggestionList] = useState({
    items: [],
    total: 0,
    limit: PAGE_SIZE,
    offset: 0,
  });
  const [suggestionsLoading, setSuggestionsLoading] = useState(
    isAlertsSuggestionsApiEnabled,
  );
  const [suggestionsError, setSuggestionsError] = useState("");
  const [actionError, setActionError] = useState("");
  const [notice, setNotice] = useState("");
  const [busySuggestionId, setBusySuggestionId] = useState(null);
  const [refreshKey, setRefreshKey] = useState(0);

  const [localPreferences, setLocalPreferences] = useState(getLocalPreferences);
  const [decisionOutcome, setDecisionOutcome] = useState(null);
  const [trackedCommands, setTrackedCommands] = useState([]);
  const [trackingTimedOut, setTrackingTimedOut] = useState(false);
  const [trackingBatchId, setTrackingBatchId] = useState(0);
  const trackedCommandsRef = useRef([]);

  useEffect(() => {
    const syncPreferences = (event) => {
      setLocalPreferences(event?.detail || getLocalPreferences());
    };
    window.addEventListener(LOCAL_PREFERENCES_UPDATED_EVENT, syncPreferences);
    return () =>
      window.removeEventListener(
        LOCAL_PREFERENCES_UPDATED_EVENT,
        syncPreferences,
      );
  }, []);

  useEffect(() => {
    let isCurrent = true;
    alertService
      .getAlerts({ status: alertStatus, limit: PAGE_SIZE, offset: alertOffset })
      .then((result) => {
        if (!isCurrent) return;
        setAlertList(normalizeAlertList(result, alertStatus, alertOffset));
      })
      .catch((error) => {
        if (!isCurrent) return;
        setAlertsError(
          getErrorMessage(error, "Không thể tải danh sách cảnh báo."),
        );
        setAlertList({
          items: [],
          total: 0,
          limit: PAGE_SIZE,
          offset: alertOffset,
          alarm_output: null,
        });
      })
      .finally(() => {
        if (isCurrent) setAlertsLoading(false);
      });

    return () => {
      isCurrent = false;
    };
  }, [alertStatus, alertOffset, refreshKey]);

  useEffect(() => {
    let isCurrent = true;
    if (!isAlertsSuggestionsApiEnabled) {
      return () => {
        isCurrent = false;
      };
    }

    suggestionService
      .getAll({
        status: suggestionStatus,
        limit: PAGE_SIZE,
        offset: suggestionOffset,
      })
      .then((result) => {
        if (!isCurrent) return;
        setSuggestionList(normalizeSuggestionList(result, suggestionOffset));
      })
      .catch((error) => {
        if (!isCurrent) return;
        setSuggestionsError(
          getErrorMessage(error, "Không thể tải danh sách đề xuất."),
        );
        setSuggestionList({
          items: [],
          total: 0,
          limit: PAGE_SIZE,
          offset: suggestionOffset,
        });
      })
      .finally(() => {
        if (isCurrent) setSuggestionsLoading(false);
      });

    return () => {
      isCurrent = false;
    };
  }, [suggestionStatus, suggestionOffset, refreshKey]);

  useEffect(() => {
    trackedCommandsRef.current = trackedCommands;
  }, [trackedCommands]);

  useEffect(() => {
    if (
      !trackingBatchId ||
      !trackedCommandsRef.current.some(
        (item) => item.executed_status === "PENDING",
      )
    ) {
      return undefined;
    }
    if (!isDeviceCommandsApiEnabled) return undefined;

    let isCurrent = true;
    let timeoutId;
    let attempts = 0;

    const pollCommands = async () => {
      attempts += 1;
      const current = trackedCommandsRef.current;
      const results = await Promise.all(
        current.map(async (item) => {
          if (item.executed_status !== "PENDING") return item;
          try {
            const result = await commandService.getCommand(item.cmd_id);
            return {
              ...item,
              executed_status: result?.executed_status || item.executed_status,
              error_code: result?.error_code || null,
              tracking_error: null,
            };
          } catch (error) {
            const stopPolling =
              error instanceof ApiError &&
              [401, 403, 404, 422, 429].includes(error.status);
            return {
              ...item,
              tracking_error: getErrorMessage(
                error,
                "Chưa đọc được kết quả command.",
              ),
              tracking_stopped: stopPolling,
            };
          }
        }),
      );

      if (!isCurrent) return;
      trackedCommandsRef.current = results;
      setTrackedCommands(results);

      const hasPending = results.some(
        (item) => item.executed_status === "PENDING",
      );
      const hasPollablePending = results.some(
        (item) => item.executed_status === "PENDING" && !item.tracking_stopped,
      );
      if (hasPollablePending && attempts < MAX_COMMAND_POLL_ATTEMPTS) {
        timeoutId = window.setTimeout(pollCommands, COMMAND_POLL_INTERVAL_MS);
      } else if (hasPending) {
        setTrackingTimedOut(true);
      }
    };

    timeoutId = window.setTimeout(pollCommands, 1500);
    return () => {
      isCurrent = false;
      window.clearTimeout(timeoutId);
    };
  }, [trackingBatchId]);

  const visibleAlerts = useMemo(
    () =>
      alertList.items.filter(
        (alert) =>
          !isAlertHiddenByPreferences(alert, localPreferences.notifications),
      ),
    [alertList.items, localPreferences.notifications],
  );
  const hiddenAlertCount = alertList.items.length - visibleAlerts.length;
  const visibleSuggestions = useMemo(
    () =>
      localPreferences.notifications.aiRecommendations
        ? suggestionList.items
        : suggestionList.items.filter((item) => item.source !== "RECOMMENDER"),
    [suggestionList.items, localPreferences.notifications.aiRecommendations],
  );
  const hiddenSuggestionCount =
    suggestionList.items.length - visibleSuggestions.length;

  function reloadAll() {
    setAlertsLoading(true);
    setSuggestionsLoading(isAlertsSuggestionsApiEnabled);
    setAlertsError("");
    setSuggestionsError("");
    setActionError("");
    setNotice("");
    setRefreshKey((current) => current + 1);
    onAlertsChanged?.();
  }

  function changeAlertStatus(status) {
    if (status === alertStatus) return;
    setAlertsLoading(true);
    setAlertsError("");
    setAlertStatus(status);
    setAlertOffset(0);
  }

  function changeSuggestionStatus(status) {
    if (status === suggestionStatus) return;
    setSuggestionsLoading(isAlertsSuggestionsApiEnabled);
    setSuggestionsError("");
    setSuggestionStatus(status);
    setSuggestionOffset(0);
    setActionError("");
    setNotice("");
    setDecisionOutcome(null);
    trackedCommandsRef.current = [];
    setTrackedCommands([]);
    setTrackingTimedOut(false);
  }

  async function decideSuggestion(suggestion, decision) {
    setBusySuggestionId(suggestion.suggestion_id);
    setActionError("");
    setNotice("");
    setTrackingTimedOut(false);

    try {
      const result = await suggestionService.decide(suggestion.suggestion_id, {
        decision,
      });
      const commandRows = decision === "CONFIRM" ? getCommandRows(result) : [];
      const initialCommands = commandRows.map((command) => ({
        device_id: command.device_id || "—",
        cmd_id: command.cmd_id,
        executed_status: "PENDING",
        error_code: null,
        tracking_error: null,
      }));
      trackedCommandsRef.current = initialCommands;
      setTrackedCommands(initialCommands);
      setDecisionOutcome({
        suggestionId: result?.suggestion_id || suggestion.suggestion_id,
        status:
          result?.status || (decision === "CONFIRM" ? "CONFIRMED" : "DECLINED"),
        commands: initialCommands,
      });
      if (initialCommands.length > 0 && !isDeviceCommandsApiEnabled) {
        setTrackingTimedOut(true);
      }
      setTrackingBatchId((current) => current + 1);
      setNotice(
        decision === "CONFIRM"
          ? "Backend đã ghi nhận quyết định xác nhận. Trạng thái thực thi thiết bị được theo dõi riêng bên dưới."
          : "Backend đã ghi nhận quyết định từ chối đề xuất.",
      );
      setRefreshKey((current) => current + 1);
      onAlertsChanged?.();
    } catch (error) {
      setActionError(
        getErrorMessage(error, "Không thể gửi quyết định cho đề xuất."),
      );
      if (error instanceof ApiError && [404, 409].includes(error.status)) {
        // The suggestion may have expired or changed on the Backend. Reload; never replay the decision automatically.
        setRefreshKey((current) => current + 1);
      }
    } finally {
      setBusySuggestionId(null);
    }
  }

  const currentLoading =
    activeSection === "alerts" ? alertsLoading : suggestionsLoading;
  const currentTotal =
    activeSection === "alerts" ? alertList.total : suggestionList.total;

  return (
    <div className="mx-auto max-w-6xl space-y-5 p-6">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 className="text-base font-semibold text-white">
            Cảnh báo & đề xuất
          </h2>
          <p className="mt-1 text-xs text-slate-500">
            {currentLoading
              ? "Đang tải dữ liệu Backend…"
              : `${currentTotal.toLocaleString("vi-VN")} bản ghi · ${activeSection === "alerts" ? "cảnh báo" : "đề xuất"}`}
          </p>
        </div>
        <button
          type="button"
          onClick={reloadAll}
          disabled={currentLoading || busySuggestionId !== null}
          className="rounded-lg bg-white/5 px-3 py-2 text-sm font-medium text-slate-300 transition hover:bg-white/10 disabled:cursor-not-allowed disabled:opacity-40"
        >
          {currentLoading ? "Đang tải…" : "↻ Tải lại"}
        </button>
      </div>

      <div className="flex flex-wrap gap-2 border-b border-white/5 pb-3">
        <button
          type="button"
          onClick={() => setActiveSection("alerts")}
          className={`rounded-lg px-4 py-2 text-sm font-medium transition ${activeSection === "alerts" ? "border border-cyan-500/30 bg-cyan-500/15 text-cyan-300" : "text-slate-400 hover:bg-white/5 hover:text-white"}`}
        >
          Cảnh báo{" "}
          <span className="ml-1 text-xs opacity-70">({alertList.total})</span>
        </button>
        <button
          type="button"
          onClick={() => setActiveSection("suggestions")}
          className={`rounded-lg px-4 py-2 text-sm font-medium transition ${activeSection === "suggestions" ? "border border-cyan-500/30 bg-cyan-500/15 text-cyan-300" : "text-slate-400 hover:bg-white/5 hover:text-white"}`}
        >
          Đề xuất{" "}
          <span className="ml-1 text-xs opacity-70">
            ({suggestionList.total})
          </span>
        </button>
      </div>

      {notice && (
        <div
          role="status"
          className="rounded-xl border border-green-500/25 bg-green-500/10 px-4 py-3 text-sm text-green-200"
        >
          {notice}
        </div>
      )}
      {actionError && (
        <div
          role="alert"
          className="rounded-xl border border-red-500/30 bg-red-500/10 px-4 py-3 text-sm text-red-200"
        >
          {actionError}
        </div>
      )}

      {activeSection === "alerts" ? (
        <section className="space-y-4">
          <div className="flex flex-wrap gap-2">
            {ALERT_STATUS_OPTIONS.map((option) => (
              <button
                key={option.value}
                type="button"
                onClick={() => changeAlertStatus(option.value)}
                disabled={alertsLoading && alertStatus === option.value}
                className={`rounded-lg px-3 py-1.5 text-sm transition ${alertStatus === option.value ? "bg-cyan-500/15 text-cyan-300 ring-1 ring-cyan-500/30" : "text-slate-400 hover:bg-white/5 hover:text-white"}`}
              >
                {option.label}
              </button>
            ))}
          </div>

          {!isAlertsSuggestionsApiEnabled && !isMockApiEnabled && (
            <div className="rounded-xl border border-amber-500/25 bg-amber-500/10 p-4 text-sm text-amber-200">
              Alerts API chưa được bật. Đặt
              VITE_ALERTS_SUGGESTIONS_API_ENABLED=true trong .env.local rồi khởi
              động lại Vite.
            </div>
          )}

          {hiddenAlertCount > 0 && (
            <p className="text-xs text-slate-500">
              {hiddenAlertCount} cảnh báo trong trang hiện tại đang được ẩn theo
              tùy chọn cá nhân. Các bản ghi vẫn được lưu ở Backend; việc ẩn
              không tắt quy tắc an ninh hoặc alarm.
            </p>
          )}
          <p className="text-xs text-slate-500">
            Tùy chọn “Cảnh báo nhiệt độ” (
            {localPreferences.notifications.temperatureAlerts ? "bật" : "tắt"})
            chưa thể lọc một loại Alert riêng: contract hiện chỉ có SENSOR_FAULT
            chung, không có kind TEMPERATURE.
          </p>

          {alertsLoading ? (
            <div className="rounded-2xl border border-white/5 bg-[#162040] py-12 text-center text-sm text-slate-400">
              Đang tải danh sách cảnh báo…
            </div>
          ) : alertsError ? (
            <div
              role="alert"
              className="rounded-2xl border border-red-500/30 bg-red-500/10 p-5 text-sm text-red-200"
            >
              {alertsError}
            </div>
          ) : (
            <>
              {alertList.alarm_output && (
                <div className="rounded-xl border border-white/10 bg-[#111b32] p-4">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <h3 className="text-sm font-semibold text-white">
                      Trạng thái yêu cầu đầu ra alarm
                    </h3>
                    <span className="rounded-full bg-white/10 px-2.5 py-1 text-[10px] font-semibold text-slate-200">
                      {alertList.alarm_output.delivery_status}
                    </span>
                  </div>
                  <div className="mt-3 grid gap-2 text-xs text-slate-400 sm:grid-cols-3">
                    <p>
                      Desired:{" "}
                      <strong className="text-slate-200">
                        {alertList.alarm_output.desired}
                      </strong>
                    </p>
                    <p>
                      Version:{" "}
                      <strong className="text-slate-200">
                        {alertList.alarm_output.version}
                      </strong>
                    </p>
                    <p>
                      Delivered version:{" "}
                      <strong className="text-slate-200">
                        {alertList.alarm_output.delivered_version}
                      </strong>
                    </p>
                  </div>
                  <p className="mt-3 text-[11px] text-amber-200/80">
                    hardware_verified:{" "}
                    {String(alertList.alarm_output.hardware_verified)}.
                    Receipt/desired state không chứng minh phần cứng đã phát âm
                    thanh thực tế.
                  </p>
                </div>
              )}

              {visibleAlerts.length === 0 ? (
                <div className="rounded-2xl border border-white/5 bg-[#162040] py-12 text-center">
                  <p className="text-sm font-medium text-slate-300">
                    {alertList.items.length > 0
                      ? "Không có cảnh báo hiển thị theo tùy chọn hiện tại"
                      : "Không có cảnh báo trong trạng thái này"}
                  </p>
                  <p className="mt-1 text-xs text-slate-500">
                    Trạng thái và vòng đời cảnh báo được quản lý bởi Backend.
                  </p>
                </div>
              ) : (
                <div className="space-y-3">
                  {visibleAlerts.map((alert) => {
                    const meta = getAlertMeta(alert);
                    const resolved = alert.status === "RESOLVED";
                    return (
                      <article
                        key={alert.alert_id}
                        className={`rounded-2xl border p-5 ${meta.classes} ${resolved ? "opacity-75" : ""}`}
                      >
                        <div className="flex flex-wrap items-start justify-between gap-3">
                          <div className="flex min-w-0 items-start gap-3">
                            <span className="text-xl" aria-hidden="true">
                              {meta.symbol}
                            </span>
                            <div className="min-w-0">
                              <div className="mb-1 flex flex-wrap items-center gap-2">
                                <h3 className="text-sm font-semibold text-white">
                                  {meta.label}
                                </h3>
                                <span
                                  className={`rounded-full px-2 py-0.5 text-[10px] font-bold ${meta.badge}`}
                                >
                                  {alert.kind}
                                </span>
                                <span className="rounded-full bg-white/10 px-2 py-0.5 text-[10px] font-semibold text-slate-200">
                                  {resolved
                                    ? "Đã giải quyết"
                                    : "Đang hoạt động"}
                                </span>
                              </div>
                              <p className="text-sm leading-relaxed text-slate-300">
                                {alert.legacy_message ||
                                  `${meta.description} Nguồn: ${alert.source_id || "—"}.`}
                              </p>
                              <div className="mt-2 flex flex-wrap gap-x-3 gap-y-1 text-[10px] text-slate-500">
                                <span>Source: {alert.source_id || "—"}</span>
                                <span>
                                  Tạo lúc: {formatTimestamp(alert.created_at)}
                                </span>
                                {resolved && (
                                  <span>
                                    Giải quyết lúc:{" "}
                                    {formatTimestamp(alert.resolved_at)}
                                  </span>
                                )}
                                <span>Version: {alert.version}</span>
                              </div>
                            </div>
                          </div>
                        </div>
                      </article>
                    );
                  })}
                </div>
              )}
              <Pagination
                total={alertList.total}
                offset={alertOffset}
                limit={PAGE_SIZE}
                disabled={alertsLoading}
                onPrevious={() => {
                  setAlertsLoading(true);
                  setAlertsError("");
                  setAlertOffset((value) => Math.max(0, value - PAGE_SIZE));
                }}
                onNext={() => {
                  setAlertsLoading(true);
                  setAlertsError("");
                  setAlertOffset((value) => value + PAGE_SIZE);
                }}
              />
            </>
          )}
        </section>
      ) : (
        <section className="space-y-4">
          <div className="flex flex-wrap gap-2">
            {SUGGESTION_STATUS_OPTIONS.map((option) => (
              <button
                key={option.value}
                type="button"
                onClick={() => changeSuggestionStatus(option.value)}
                disabled={
                  suggestionsLoading && suggestionStatus === option.value
                }
                className={`rounded-lg px-3 py-1.5 text-xs transition ${suggestionStatus === option.value ? "bg-cyan-500/15 text-cyan-300 ring-1 ring-cyan-500/30" : "text-slate-400 hover:bg-white/5 hover:text-white"}`}
              >
                {option.label}
              </button>
            ))}
          </div>

          {hiddenSuggestionCount > 0 && (
            <p className="text-xs text-slate-500">
              {hiddenSuggestionCount} đề xuất RECOMMENDER trong trang hiện tại
              đang được ẩn theo tùy chọn cá nhân. Các đề xuất TEMP_RULE vẫn hiển
              thị.
            </p>
          )}

          {!isAlertsSuggestionsApiEnabled && !isMockApiEnabled && (
            <div className="rounded-xl border border-amber-500/25 bg-amber-500/10 p-4 text-sm text-amber-200">
              Suggestions API chưa được bật. Đặt
              VITE_ALERTS_SUGGESTIONS_API_ENABLED=true trong .env.local rồi khởi
              động lại Vite.
            </div>
          )}

          {suggestionsLoading ? (
            <div className="rounded-2xl border border-white/5 bg-[#162040] py-12 text-center text-sm text-slate-400">
              Đang tải danh sách đề xuất…
            </div>
          ) : suggestionsError ? (
            <div
              role="alert"
              className="rounded-2xl border border-red-500/30 bg-red-500/10 p-5 text-sm text-red-200"
            >
              {suggestionsError}
            </div>
          ) : visibleSuggestions.length === 0 ? (
            <div className="rounded-2xl border border-white/5 bg-[#162040] py-12 text-center">
              <p className="text-sm font-medium text-slate-300">
                {suggestionList.items.length > 0
                  ? "Không có đề xuất hiển thị theo tùy chọn hiện tại"
                  : "Không có đề xuất trong trạng thái này"}
              </p>
              <p className="mt-1 text-xs text-slate-500">
                Backend chỉ trả các đề xuất thực sự đã ghi nhận; Frontend không
                tự tạo suggestion giả.
              </p>
            </div>
          ) : (
            <div className="space-y-3">
              {visibleSuggestions.map((suggestion) => {
                const statusMeta =
                  SUGGESTION_STATUS_META[suggestion.status] ||
                  SUGGESTION_STATUS_META.SKIPPED;
                const recommendation = suggestion.recommendation;
                const actions = getSuggestionActions(suggestion);
                const busy = busySuggestionId === suggestion.suggestion_id;
                return (
                  <article
                    key={suggestion.suggestion_id}
                    className="rounded-2xl border border-white/10 bg-[#121d34] p-5"
                  >
                    <div className="flex flex-wrap items-start justify-between gap-3">
                      <div className="min-w-0">
                        <div className="mb-2 flex flex-wrap items-center gap-2">
                          <span className="rounded-full bg-cyan-500/15 px-2.5 py-1 text-[10px] font-semibold text-cyan-300">
                            {formatSource(suggestion.source)}
                          </span>
                          <span
                            className={`rounded-full px-2.5 py-1 text-[10px] font-semibold ${statusMeta.classes}`}
                          >
                            {statusMeta.label}
                          </span>
                          {recommendation?.type && (
                            <span className="rounded-full bg-white/5 px-2.5 py-1 text-[10px] text-slate-400">
                              {recommendation.type}
                            </span>
                          )}
                        </div>
                        <h3 className="text-sm font-semibold text-white">
                          {recommendation?.type === "ACTION_SCENARIO"
                            ? "Kịch bản hành động"
                            : recommendation?.type === "TIME_AUTOMATION"
                              ? "Đề xuất lịch tự động"
                              : formatIntent(suggestion.intent)}
                        </h3>
                      </div>
                      {suggestion.status === "PENDING" && (
                        <span className="rounded-full bg-yellow-500/10 px-2.5 py-1 text-[10px] text-yellow-300">
                          Chờ quyết định
                        </span>
                      )}
                    </div>

                    {suggestion.reason && (
                      <p className="mt-3 text-sm leading-relaxed text-slate-300">
                        {suggestion.reason}
                      </p>
                    )}
                    {!suggestion.reason && recommendation?.reason && (
                      <p className="mt-3 text-sm leading-relaxed text-slate-300">
                        {recommendation.reason}
                      </p>
                    )}

                    {actions.length > 0 && (
                      <div className="mt-4 rounded-xl border border-white/5 bg-black/10 p-3">
                        <p className="mb-2 text-[11px] font-semibold uppercase tracking-wide text-slate-500">
                          {actions.length > 1
                            ? `${actions.length} hành động trong nhóm`
                            : "Hành động đề xuất"}
                        </p>
                        <div className="space-y-2">
                          {actions.map((action, index) => (
                            <div
                              key={
                                action.action_key ||
                                `${action.device_id}-${action.intent}-${index}`
                              }
                              className="flex flex-wrap items-center justify-between gap-2 text-sm"
                            >
                              <span className="text-slate-200">
                                {formatIntent(action.intent)}
                              </span>
                              <span className="font-mono text-[11px] text-slate-500">
                                {action.device_id}
                              </span>
                            </div>
                          ))}
                        </div>
                      </div>
                    )}

                    {recommendation?.schedule && (
                      <div className="mt-3 text-xs text-slate-400">
                        Lịch gợi ý:{" "}
                        <strong className="text-slate-200">
                          {recommendation.schedule.suggested_time}
                        </strong>
                        <span className="ml-2">
                          ({recommendation.schedule.day_scope})
                        </span>
                      </div>
                    )}

                    <div className="mt-3 flex flex-wrap gap-x-4 gap-y-1 text-[10px] text-slate-500">
                      <span>
                        Tạo lúc: {formatTimestamp(suggestion.created_at)}
                      </span>
                      <span>
                        Hết hạn: {formatTimestamp(suggestion.expires_at)}
                      </span>
                      {Number.isFinite(recommendation?.score) && (
                        <span>
                          Điểm: {recommendation.score.toFixed(2)} (
                          {recommendation.score_metric || "score"})
                        </span>
                      )}
                      {Number.isInteger(recommendation?.support_count) && (
                        <span>Support: {recommendation.support_count}</span>
                      )}
                    </div>

                    {suggestion.status === "PENDING" && (
                      <div className="mt-4 flex flex-wrap gap-2">
                        <button
                          type="button"
                          onClick={() =>
                            decideSuggestion(suggestion, "CONFIRM")
                          }
                          disabled={busySuggestionId !== null}
                          className="rounded-lg border border-green-500/25 bg-green-500/15 px-4 py-2 text-sm font-medium text-green-200 transition hover:bg-green-500/25 disabled:cursor-not-allowed disabled:opacity-40"
                        >
                          {busy ? "Đang gửi…" : "Đồng ý"}
                        </button>
                        <button
                          type="button"
                          onClick={() =>
                            decideSuggestion(suggestion, "DECLINE")
                          }
                          disabled={busySuggestionId !== null}
                          className="rounded-lg border border-white/10 bg-white/5 px-4 py-2 text-sm font-medium text-slate-300 transition hover:bg-white/10 disabled:cursor-not-allowed disabled:opacity-40"
                        >
                          {busy ? "Đang gửi…" : "Từ chối"}
                        </button>
                      </div>
                    )}
                  </article>
                );
              })}
            </div>
          )}

          {decisionOutcome && (
            <div className="space-y-3 rounded-2xl border border-cyan-500/20 bg-cyan-500/5 p-4">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <h3 className="text-sm font-semibold text-white">
                  Kết quả quyết định suggestion
                </h3>
                <span className="rounded-full bg-cyan-500/15 px-2.5 py-1 text-[10px] font-semibold text-cyan-200">
                  {decisionOutcome.status}
                </span>
              </div>
              <p className="text-xs text-slate-400">
                Suggestion ID: {decisionOutcome.suggestionId}
              </p>
              {trackedCommands.length === 0 ? (
                <p className="text-xs text-slate-400">
                  Response không có command ID để theo dõi. Trạng thái
                  suggestion không được xem là bằng chứng thiết bị đã thực thi.
                </p>
              ) : (
                <div className="space-y-2">
                  {trackedCommands.map((command) => {
                    const meta =
                      COMMAND_STATUS_META[command.executed_status] ||
                      COMMAND_STATUS_META.PENDING;
                    return (
                      <div
                        key={command.cmd_id}
                        className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-white/5 bg-black/10 px-3 py-2"
                      >
                        <div className="min-w-0">
                          <p className="text-xs font-medium text-slate-200">
                            {command.device_id}
                          </p>
                          <p className="truncate font-mono text-[10px] text-slate-500">
                            {command.cmd_id}
                          </p>
                          {command.error_code && (
                            <p className="mt-1 text-[10px] text-red-300">
                              {command.error_code}
                            </p>
                          )}
                          {command.tracking_error && (
                            <p className="mt-1 text-[10px] text-amber-300">
                              {command.tracking_error}
                            </p>
                          )}
                        </div>
                        <span
                          className={`rounded-full px-2.5 py-1 text-[10px] font-semibold ${meta.classes}`}
                        >
                          {meta.label}
                        </span>
                      </div>
                    );
                  })}
                </div>
              )}
              {trackingTimedOut &&
                trackedCommands.some(
                  (command) => command.executed_status === "PENDING",
                ) && (
                  <p className="text-xs text-amber-200/80">
                    {!isDeviceCommandsApiEnabled
                      ? "Command Detail API chưa bật (VITE_COMMANDS_API_ENABLED). Backend đã ghi nhận quyết định, nhưng giao diện chưa thể đọc kết quả command."
                      : trackedCommands.some(
                            (command) => command.tracking_stopped,
                          )
                        ? "Backend không cho phép đọc một hoặc nhiều command hoặc yêu cầu bị giới hạn. Kết quả vẫn chưa xác định; không gửi lại hành động."
                        : "Đã hết lượt tự động theo dõi. Command vẫn ở trạng thái chưa có kết quả cuối; không gửi lại hành động. Tải lại trạng thái sau hoặc kiểm tra Devices."}
                  </p>
                )}
              <p className="text-[11px] text-slate-500">
                CONFIRMED chỉ là Backend tiếp nhận quyết định. Chỉ trạng thái
                command mới phản ánh kết quả thực thi; UNKNOWN không được xem là
                thành công hay thất bại.
              </p>
            </div>
          )}

          <Pagination
            total={suggestionList.total}
            offset={suggestionOffset}
            limit={PAGE_SIZE}
            disabled={suggestionsLoading}
            onPrevious={() => {
              setSuggestionsLoading(true);
              setSuggestionsError("");
              setSuggestionOffset((value) => Math.max(0, value - PAGE_SIZE));
            }}
            onNext={() => {
              setSuggestionsLoading(true);
              setSuggestionsError("");
              setSuggestionOffset((value) => value + PAGE_SIZE);
            }}
          />
        </section>
      )}

      {!isAlertsSuggestionsApiEnabled && isMockApiEnabled && (
        <p className="text-[11px] text-slate-500">
          Đang dùng dữ liệu mô phỏng. Mock hiện chỉ có Alerts mẫu; Suggestions
          chỉ xuất hiện khi bật Backend API.
        </p>
      )}
    </div>
  );
}
