import { useCallback, useEffect, useMemo, useState } from "react";
import { FanIconLg, DoorIconLg } from "../components/icons/Icons";
import { isDeviceCommandsApiEnabled } from "../api/client";
import { useRealtimeInvalidation } from "../hooks/useRealtimeInvalidation";
import { deviceService } from "../services/deviceService";
import {
  commandService,
  createClientRequestId,
  isAmbiguousCommandError,
} from "../services/commandService";

// LED observations have an 8-second freshness window in the backend contract.
// Keep device snapshots frequent enough to receive fresh observations, but
// refresh the comparatively slow-changing Gateway connection catalog less often.
const DEVICE_SNAPSHOT_POLL_MS = 5000;
const GATEWAY_SNAPSHOT_POLL_MS = 10000;

const DEVICE_STATE = {
  ON: { label: "ĐANG BẬT", style: "border-emerald-400/20 bg-emerald-400/10 text-emerald-300" },
  OFF: { label: "ĐANG TẮT", style: "border-slate-400/20 bg-slate-400/10 text-slate-300" },
  OPEN: { label: "ĐANG MỞ", style: "border-amber-400/20 bg-amber-400/10 text-amber-300" },
  CLOSED: { label: "ĐANG ĐÓNG", style: "border-slate-400/20 bg-slate-400/10 text-slate-300" },
  UNKNOWN: { label: "CHƯA XÁC ĐỊNH", style: "border-amber-400/20 bg-amber-400/10 text-amber-300" },
};

const GATEWAY_STATE = {
  ONLINE: { label: "ONLINE", style: "text-emerald-300 bg-emerald-400/10 border-emerald-400/20" },
  OFFLINE: { label: "OFFLINE", style: "text-red-300 bg-red-400/10 border-red-400/20" },
  UNKNOWN: { label: "UNKNOWN", style: "text-amber-300 bg-amber-400/10 border-amber-400/20" },
};

const COMMAND_STATE = {
  PENDING: { label: "ĐÃ TIẾP NHẬN · ĐANG XỬ LÝ", style: "text-cyan-200 bg-cyan-400/10 border-cyan-400/20" },
  UNKNOWN: { label: "CHƯA XÁC ĐỊNH KẾT QUẢ", style: "text-amber-200 bg-amber-400/10 border-amber-400/20" },
  SUCCEEDED: { label: "THỰC THI THÀNH CÔNG", style: "text-emerald-200 bg-emerald-400/10 border-emerald-400/20" },
  FAILED: { label: "THỰC THI THẤT BẠI", style: "text-red-200 bg-red-400/10 border-red-400/20" },
  REJECTED: { label: "BỊ TỪ CHỐI", style: "text-red-200 bg-red-400/10 border-red-400/20" },
};

const COMMAND_ERROR_LABELS = {
  GATEWAY_OFFLINE: "Gateway đang ngoại tuyến.",
  GATEWAY_UNAVAILABLE: "Gateway chưa sẵn sàng hoặc chưa đồng bộ điều khiển.",
  DEVICE_BUSY: "Thiết bị đang xử lý một lệnh khác.",
  DEVICE_RESULT_UNRESOLVED: "Kết quả lệnh trước chưa xác định; không thể gửi lệnh mới.",
  PRIORITY_BLOCKED: "Thao tác bị chặn bởi ưu tiên hoặc chính sách an toàn.",
  COMMAND_NOT_DISPATCHED: "Lệnh chưa được gửi tới Gateway.",
  COMMAND_EXPIRED: "Lệnh đã hết thời hạn thực thi.",
  CLOCK_UNTRUSTED: "Đồng hồ Gateway chưa được xác nhận tin cậy.",
  STORAGE_FULL: "Backend hoặc Gateway không đủ dung lượng lưu trữ.",
  DEVICE_FAILURE: "Gateway báo thiết bị thực thi thất bại.",
  ACK_TIMEOUT: "Đã quá thời hạn chờ bằng chứng từ Gateway.",
  GATEWAY_DISCONNECTED: "Gateway bị ngắt kết nối trong quá trình xử lý.",
  BACKEND_RESTART: "Backend đã khởi động lại trong quá trình xử lý.",
  TRANSPORT_UNCERTAIN: "Không xác định được kết quả truyền lệnh.",
  REQUEST_ID_CONFLICT: "Mã yêu cầu đã được dùng cho nội dung khác. Không tự gửi lệnh mới.",
  COMMAND_CAPACITY_UNAVAILABLE: "Backend đang quá tải lệnh. Hãy chờ rồi đối soát cùng yêu cầu.",
};

function formatDateTime(value) {
  if (!value) return "Chưa có ghi nhận";
  const date = new Date(value);
  return Number.isNaN(date.getTime())
    ? "Thời điểm không hợp lệ"
    : date.toLocaleString("vi-VN", { hour12: false });
}

function getGatewayState(gateway) {
  return GATEWAY_STATE[gateway?.connection?.status] || GATEWAY_STATE.UNKNOWN;
}

function getDeviceState(device) {
  return DEVICE_STATE[device?.confirmed_state] || DEVICE_STATE.UNKNOWN;
}

function getCommandErrorText(error) {
  const code = error?.code || error?.body?.code;
  const friendly = COMMAND_ERROR_LABELS[code] || error?.detail || error?.message || "Không thể xử lý yêu cầu điều khiển.";
  const details = [];
  if (code) details.push(`Mã: ${code}`);
  if (error?.requestId) details.push(`Request ID: ${error.requestId}`);
  if (error?.retryAfter) details.push(`Thử lại sau ${error.retryAfter} giây`);
  return details.length ? `${friendly} (${details.join(" · ")})` : friendly;
}

function getRetryDelayMs(error, fallbackMs = 5000) {
  const retryAfter = error?.retryAfter;
  if (retryAfter !== null && retryAfter !== undefined && retryAfter !== "") {
    const seconds = Number(retryAfter);
    if (Number.isFinite(seconds) && seconds >= 0) {
      return Math.max(fallbackMs, seconds * 1000);
    }
    const retryAt = Date.parse(String(retryAfter));
    if (Number.isFinite(retryAt)) {
      return Math.max(fallbackMs, retryAt - Date.now());
    }
  }
  return fallbackMs;
}

function mergeCommand(current, incoming) {
  if (!incoming) return current;
  if (!current || current.cmd_id !== incoming.cmd_id) return incoming;
  const currentVersion = Number(current.result_version || 0);
  const incomingVersion = Number(incoming.result_version || 0);
  if (incomingVersion < currentVersion) return current;
  if (incomingVersion === currentVersion) {
    const currentTime = Date.parse(current.status_as_of || "") || 0;
    const incomingTime = Date.parse(incoming.status_as_of || "") || 0;
    if (incomingTime <= currentTime) return current;
  }
  return incoming;
}

function BackendDeviceCard({
  device,
  gateway,
  command,
  attempt,
  actionError,
  commandCheckError,
  onRequest,
  onRetrySameRequest,
  onRefreshCommand,
  disabled,
  safetyNow,
}) {
  const gatewayStatus = getGatewayState(gateway);
  const state = getDeviceState(device);
  const commandStatus = command ? COMMAND_STATE[command.executed_status] : null;
  const commandUnresolved = ["PENDING", "UNKNOWN"].includes(command?.executed_status);
  const ledAlert = device.type === "LED" ? device.led_alert : null;
  const ledOverlayFresh = Boolean(
    ledAlert?.state === "INACTIVE" &&
    ledAlert.valid_until &&
    Date.parse(ledAlert.valid_until) > safetyNow,
  );
  const gatewayOnline = gateway?.connection?.status === "ONLINE";
  const controlsBlocked = disabled || !gatewayOnline || commandUnresolved || Boolean(attempt);
  const ledBlocked = device.type === "LED" && !ledOverlayFresh;

  const actions = device.type === "FAN" || device.type === "LED"
    ? [
        { label: "Bật", state: "ON", active: device.confirmed_state === "ON" },
        { label: "Tắt", state: "OFF", active: device.confirmed_state === "OFF" },
      ]
    : device.type === "SERVO"
      ? [
          { label: "Mở cửa", state: "OPEN", active: device.confirmed_state === "OPEN" },
          { label: "Đóng cửa", state: "CLOSED", active: device.confirmed_state === "CLOSED" },
        ]
      : [];

  return (
    <article className="flex min-w-0 flex-col gap-4 rounded-2xl border border-white/5 bg-[#162040] p-5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <p className="text-[10px] uppercase tracking-wider text-slate-500">{device.type}</p>
          <h3 className="mt-1 truncate text-base font-semibold text-white">{device.name}</h3>
          <p className="mt-1 break-all font-mono text-[10px] text-slate-500">ID: {device.device_id}</p>
        </div>
        <span className={`rounded-full border px-2 py-1 text-[10px] font-semibold ${state.style}`}>
          {state.label}
        </span>
      </div>

      <div className="flex items-center gap-4 rounded-xl border border-white/5 bg-black/10 px-4 py-4">
        <div className={`flex h-14 w-14 shrink-0 items-center justify-center rounded-full border ${device.confirmed_state === "ON" || device.confirmed_state === "OPEN" ? "border-cyan-400/30 bg-cyan-400/10 text-cyan-300" : "border-white/10 text-slate-400"}`}>
          {device.type === "FAN" ? <span className="h-8 w-8"><FanIconLg /></span> : device.type === "SERVO" ? <span className="h-8 w-8"><DoorIconLg /></span> : <span className={`h-5 w-5 rounded-full ${device.confirmed_state === "ON" ? "bg-red-400 shadow-lg shadow-red-400/40" : "bg-slate-600"}`} />}
        </div>
        <div className="min-w-0 flex-1">
          <p className="text-xs text-slate-400">Gateway connection</p>
          <span className={`mt-1 inline-flex rounded-full border px-2 py-0.5 text-[10px] font-semibold ${gatewayStatus.style}`}>
            {gatewayStatus.label}
          </span>
          <p className="mt-1 truncate text-[10px] text-slate-500">{device.gateway_id}</p>
        </div>
      </div>

      {device.type === "LED" && (
        <div className={`rounded-xl border px-3 py-2 ${ledAlert?.state === "ACTIVE" ? "border-red-400/20 bg-red-400/10" : ledOverlayFresh ? "border-emerald-400/20 bg-emerald-400/10" : "border-amber-400/20 bg-amber-400/10"}`}>
          <div className="flex items-center justify-between gap-2">
            <span className="text-[11px] font-semibold text-slate-200">LED safety overlay</span>
            <span className="text-[10px] font-semibold text-slate-300">{ledAlert?.state || "UNKNOWN"}</span>
          </div>
          <p className="mt-1 text-[10px] text-slate-400">
            {ledAlert?.state === "ACTIVE"
              ? `Đang có lý do an toàn: ${(ledAlert.reasons || []).join(", ") || "không rõ"}.`
              : ledOverlayFresh
                ? `Quan sát lúc ${formatDateTime(ledAlert.observed_at)}.`
                : "Chưa có quan sát INACTIVE còn hiệu lực; điều khiển LED đang khóa."}
          </p>
          <p className="mt-1 text-[10px] text-slate-500">Overlay an toàn độc lập với ON/OFF của LED.</p>
        </div>
      )}

      <div className="space-y-1 text-[10px] text-slate-500">
        <p>Trạng thái xác nhận lúc: {formatDateTime(device.last_updated)}</p>
        <p>Nguồn xác nhận: {device.last_updated_source || "Chưa xác định"}</p>
        <p>Manual override đến: {formatDateTime(device.manual_override_until)}</p>
        {device.last_command_id && <p className="break-all">Lệnh gần nhất: {device.last_command_id}</p>}
      </div>

      <div className="grid grid-cols-2 gap-2">
        {actions.map((action) => (
          <button
            key={action.state}
            type="button"
            disabled={controlsBlocked || (device.type === "LED" && ledBlocked)}
            onClick={() => onRequest(device, action.state)}
            className={`rounded-lg border px-3 py-2.5 text-xs font-semibold transition disabled:cursor-not-allowed disabled:opacity-40 ${action.active ? "border-cyan-400/30 bg-cyan-400/15 text-cyan-200" : "border-white/10 bg-white/5 text-slate-200 hover:bg-white/10"}`}
          >
            {action.label}
          </button>
        ))}
      </div>

      {!gatewayOnline && (
        <p className="text-[11px] text-red-300">Gateway chưa ONLINE. Không thể gửi lệnh.</p>
      )}
      {commandUnresolved && (
        <p className="text-[11px] text-amber-200">
          {command.executed_status === "PENDING"
            ? "Backend đã nhận lệnh. Chưa có bằng chứng thực thi; không gửi lệnh mới cho thiết bị này."
            : "Kết quả lệnh chưa xác định. Thiết bị có thể đã thực hiện; không gửi lại dưới một request ID mới."}
        </p>
      )}
      {ledBlocked && device.type === "LED" && gatewayOnline && (
        <p className="text-[11px] text-amber-200">Điều khiển LED đang khóa cho đến khi safety overlay INACTIVE còn hiệu lực.</p>
      )}

      {attempt && (
        <div className="rounded-xl border border-amber-400/20 bg-amber-400/10 p-3">
          <p className="text-xs font-semibold text-amber-100">Chưa xác định phản hồi của lần gửi trước</p>
          <p className="mt-1 text-[10px] leading-5 text-amber-100/80">
            Request ID: <span className="font-mono">{attempt.clientRequestId}</span><br />
            Payload vẫn được giữ nguyên. Chỉ đối soát bằng cùng ID và cùng nội dung; không tạo lệnh mới.
          </p>
          {attempt.error && <p className="mt-2 text-[11px] text-amber-100">{attempt.error}</p>}
          <button
            type="button"
            onClick={() => onRetrySameRequest(device, attempt)}
            disabled={attempt.submitting}
            className="mt-3 rounded-lg border border-amber-300/20 bg-amber-300/10 px-3 py-2 text-[11px] font-semibold text-amber-100 hover:bg-amber-300/20 disabled:opacity-50"
          >
            {attempt.submitting ? "Đang đối soát…" : "Đối soát bằng cùng request ID"}
          </button>
        </div>
      )}

      {command && (
        <div className="rounded-xl border border-white/10 bg-black/10 p-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <span className="text-[10px] uppercase tracking-wide text-slate-500">Command lifecycle</span>
            {commandStatus && <span className={`rounded-full border px-2 py-1 text-[9px] font-semibold ${commandStatus.style}`}>{commandStatus.label}</span>}
          </div>
          <p className="mt-2 break-all font-mono text-[10px] text-slate-400">{command.cmd_id}</p>
          <p className="mt-1 text-[10px] text-slate-500">Yêu cầu: {command.requested_state} · Version: {command.result_version} · Cập nhật: {formatDateTime(command.status_as_of)}</p>
          {command.error_code && (
            <p className="mt-2 text-[11px] text-amber-200">{COMMAND_ERROR_LABELS[command.error_code] || command.error_code}</p>
          )}
          {command.executed_status === "PENDING" && (
            <p className="mt-2 text-[10px] text-slate-400">HTTP 202 chỉ xác nhận Backend đã nhận lệnh, không xác nhận thiết bị đã thực thi.</p>
          )}
          {command.executed_status === "SUCCEEDED" && (
            <p className="mt-2 text-[10px] text-emerald-200">Đã có evidence thành công. Giao diện đã đọc lại Devices để lấy trạng thái xác nhận.</p>
          )}
          {commandCheckError && (
            <p className="mt-2 text-[10px] text-amber-200">Chưa đọc được command detail: {commandCheckError}</p>
          )}
          {(command.executed_status === "UNKNOWN" || commandCheckError || ["SUCCEEDED", "FAILED", "REJECTED"].includes(command.executed_status)) && (
            <button
              type="button"
              onClick={() => onRefreshCommand(device.device_id, command.cmd_id)}
              className="mt-2 text-[10px] font-semibold text-cyan-300 underline underline-offset-2"
            >
              {command.executed_status === "UNKNOWN" ? "Kiểm tra lại kết quả chưa xác định" : "Đọc lại kết quả lệnh"}
            </button>
          )}
        </div>
      )}

      {actionError && (
        <div role="alert" className="rounded-lg border border-red-400/20 bg-red-400/10 px-3 py-2 text-[11px] text-red-200">
          {actionError}
        </div>
      )}
    </article>
  );
}

function BackendDevicesPage() {
  const [devices, setDevices] = useState([]);
  const [gateways, setGateways] = useState([]);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [loadError, setLoadError] = useState("");
  const [refreshKey, setRefreshKey] = useState(0);
  const [devicePollKey, setDevicePollKey] = useState(0);
  const [gatewayPollKey, setGatewayPollKey] = useState(0);
  const [safetyNow, setSafetyNow] = useState(() => Date.now());
  const [commandsByDevice, setCommandsByDevice] = useState({});
  const [attemptsByDevice, setAttemptsByDevice] = useState({});
  const [actionErrors, setActionErrors] = useState({});
  const [commandCheckErrors, setCommandCheckErrors] = useState({});
  const [pollBlockedByDevice, setPollBlockedByDevice] = useState({});

  const gatewayById = useMemo(
    () => Object.fromEntries(gateways.map((gateway) => [gateway.gateway_id, gateway])),
    [gateways],
  );

  useRealtimeInvalidation(
    ["device.updated", "gateway.connection_changed", "command.updated"],
    () => {
      setRefreshing(true);
      setRefreshKey((value) => value + 1);
    },
  );

  useEffect(() => {
    const controller = new AbortController();
    let active = true;

    // Let StrictMode's immediate development cleanup cancel before issuing GETs.
    const loadTimer = window.setTimeout(() => {
      deviceService
        .getBackendSnapshot({ signal: controller.signal })
        .then((snapshot) => {
          if (!active) return;
          setDevices(snapshot.devices);
          setGateways(snapshot.gateways);
          setSafetyNow(Date.now());
          setLoadError("");
        })
        .catch((error) => {
          if (!active || error?.code === "REQUEST_ABORTED") return;
          setLoadError(getCommandErrorText(error));
        })
        .finally(() => {
          if (!active) return;
          setLoading(false);
          setRefreshing(false);
        });
    }, 0);

    return () => {
      active = false;
      window.clearTimeout(loadTimer);
      controller.abort();
    };
  }, [refreshKey]);

  // Poll only the device catalog for LED safety observations. Gateway status is
  // fetched on a slower cadence because it changes less frequently.
  useEffect(() => {
    if (devicePollKey === 0) return undefined;
    const controller = new AbortController();
    let active = true;

    deviceService
      .getBackendDevices({ signal: controller.signal })
      .then((items) => {
        if (!active) return;
        setDevices(items);
        setSafetyNow(Date.now());
        setLoadError("");
      })
      .catch((error) => {
        if (!active || error?.code === "REQUEST_ABORTED") return;
        setLoadError(getCommandErrorText(error));
      });

    return () => {
      active = false;
      controller.abort();
    };
  }, [devicePollKey]);

  useEffect(() => {
    if (gatewayPollKey === 0) return undefined;
    const controller = new AbortController();
    let active = true;

    deviceService
      .getBackendGateways({ signal: controller.signal })
      .then((items) => {
        if (!active) return;
        setGateways(items);
        setLoadError("");
      })
      .catch((error) => {
        if (!active || error?.code === "REQUEST_ABORTED") return;
        setLoadError(getCommandErrorText(error));
      });

    return () => {
      active = false;
      controller.abort();
    };
  }, [gatewayPollKey]);

  // The UI must close the LED control gate exactly when valid_until passes,
  // without depending on a network request or a React re-render from polling.
  const nextLedExpiry = useMemo(() => {
    const expiries = devices
      .filter((device) => device.type === "LED" && device.led_alert?.state === "INACTIVE")
      .map((device) => Date.parse(device.led_alert?.valid_until || ""))
      .filter((timestamp) => Number.isFinite(timestamp) && timestamp > safetyNow);
    return expiries.length ? Math.min(...expiries) : null;
  }, [devices, safetyNow]);

  useEffect(() => {
    if (nextLedExpiry === null) return undefined;
    const timer = window.setTimeout(
      () => setSafetyNow(Date.now()),
      Math.max(0, nextLedExpiry - Date.now() + 10),
    );
    return () => window.clearTimeout(timer);
  }, [nextLedExpiry]);

  // Do not poll while the tab is in the background. Resync immediately when
  // the user returns so stale gateway status or LED observations are not reused.
  useEffect(() => {
    const pollDevices = () => {
      if (document.visibilityState === "visible") {
        setDevicePollKey((current) => current + 1);
      }
    };
    const pollGateways = () => {
      if (document.visibilityState === "visible") {
        setGatewayPollKey((current) => current + 1);
      }
    };
    const onVisibilityChange = () => {
      if (document.visibilityState !== "visible") return;
      // Re-evaluate expired safety observations before the backgrounded page
      // can accept another click; the API refresh may complete afterward.
      setSafetyNow(Date.now());
      pollDevices();
      pollGateways();
    };

    const deviceTimer = window.setInterval(pollDevices, DEVICE_SNAPSHOT_POLL_MS);
    const gatewayTimer = window.setInterval(pollGateways, GATEWAY_SNAPSHOT_POLL_MS);
    document.addEventListener("visibilitychange", onVisibilityChange);

    return () => {
      window.clearInterval(deviceTimer);
      window.clearInterval(gatewayTimer);
      document.removeEventListener("visibilitychange", onVisibilityChange);
    };
  }, []);

  const updateCommand = useCallback((deviceId, incoming) => {
    setCommandsByDevice((current) => {
      const previous = current[deviceId];
      const merged = mergeCommand(previous, incoming);
      if (merged === previous) return current;
      return { ...current, [deviceId]: merged };
    });
  }, []);

  const refreshDeviceSnapshot = useCallback(() => {
    setRefreshing(true);
    setRefreshKey((current) => current + 1);
  }, []);

  const pollTargets = useMemo(
    () => Object.entries(commandsByDevice).filter(([deviceId, command]) =>
      command?.cmd_id &&
      !pollBlockedByDevice[deviceId] &&
      ["PENDING", "UNKNOWN"].includes(command.executed_status),
    ),
    [commandsByDevice, pollBlockedByDevice],
  );

  useEffect(() => {
    if (pollTargets.length === 0) return undefined;
    let cancelled = false;
    const timers = new Set();

    const schedulePoll = (deviceId, command, delay) => {
      const timer = window.setTimeout(async () => {
        timers.delete(timer);
        if (cancelled) return;
        let nextCommand = command;
        let nextDelay = delay;
        let continuePolling = true;

        try {
          const latest = await commandService.getCommand(command.cmd_id);
          if (cancelled) return;
          nextCommand = latest;
          updateCommand(deviceId, latest);
          setCommandCheckErrors((current) => {
            if (!current[deviceId]) return current;
            const next = { ...current };
            delete next[deviceId];
            return next;
          });
          if (["SUCCEEDED", "FAILED", "REJECTED"].includes(latest.executed_status)) {
            refreshDeviceSnapshot();
            continuePolling = false;
          } else {
            nextDelay = latest.executed_status === "UNKNOWN" ? 5000 : 2500;
          }
        } catch (error) {
          if (cancelled) return;
          setCommandCheckErrors((current) => ({
            ...current,
            [deviceId]: error?.status === 404 || error?.status === 403
              ? "Backend không cho phép đọc command này (có thể khác owner/quyền). Không suy đoán kết quả."
              : getCommandErrorText(error),
          }));
          if (error?.status === 404 || error?.status === 403) {
            setPollBlockedByDevice((current) => ({ ...current, [deviceId]: true }));
            continuePolling = false;
          } else {
            nextDelay = getRetryDelayMs(error, 5000);
          }
        }

        if (continuePolling && !cancelled) {
          schedulePoll(deviceId, nextCommand, nextDelay);
        }
      }, delay);
      timers.add(timer);
    };

    pollTargets.forEach(([deviceId, command]) => {
      schedulePoll(deviceId, command, command.executed_status === "UNKNOWN" ? 5000 : 2500);
    });

    return () => {
      cancelled = true;
      timers.forEach((timer) => window.clearTimeout(timer));
      timers.clear();
    };
  }, [pollTargets, refreshDeviceSnapshot, updateCommand]);

  const submitAttempt = async (device, attempt) => {
    setActionErrors((current) => ({ ...current, [device.device_id]: "" }));
    setCommandCheckErrors((current) => ({ ...current, [device.device_id]: "" }));
    setPollBlockedByDevice((current) => ({ ...current, [device.device_id]: false }));
    setAttemptsByDevice((current) => ({
      ...current,
      [device.device_id]: { ...attempt, submitting: true, error: "" },
    }));

    try {
      const command = await commandService.createManualCommand({
        clientRequestId: attempt.clientRequestId,
        deviceId: attempt.deviceId,
        requestedState: attempt.requestedState,
      });
      setAttemptsByDevice((current) => {
        const next = { ...current };
        delete next[device.device_id];
        return next;
      });
      updateCommand(device.device_id, command);
      if (["SUCCEEDED", "FAILED", "REJECTED"].includes(command.executed_status)) {
        refreshDeviceSnapshot();
      }
    } catch (error) {
      if (isAmbiguousCommandError(error)) {
        setAttemptsByDevice((current) => ({
          ...current,
          [device.device_id]: {
            ...attempt,
            submitting: false,
            error: `${getCommandErrorText(error)}. Có thể đối soát bằng chính request ID này.`,
          },
        }));
      } else {
        setAttemptsByDevice((current) => {
          const next = { ...current };
          delete next[device.device_id];
          return next;
        });
        setActionErrors((current) => ({
          ...current,
          [device.device_id]: getCommandErrorText(error),
        }));
      }
    }
  };

  const handleRequestCommand = (device, requestedState) => {
    const currentCommand = commandsByDevice[device.device_id];
    if (["PENDING", "UNKNOWN"].includes(currentCommand?.executed_status)) return;
    if (attemptsByDevice[device.device_id]) return;

    let clientRequestId;
    try {
      clientRequestId = createClientRequestId();
    } catch (error) {
      setActionErrors((current) => ({ ...current, [device.device_id]: error.message }));
      return;
    }

    const attempt = {
      clientRequestId,
      deviceId: device.device_id,
      requestedState,
      submitting: false,
      error: "",
      createdAt: new Date().toISOString(),
    };
    submitAttempt(device, attempt);
  };

  const handleRetrySameRequest = (device, attempt) => {
    // Explicit user-triggered reconciliation: same UUID and exact same payload.
    submitAttempt(device, attempt);
  };

  const handleRefreshCommand = async (deviceId, commandId) => {
    setCommandCheckErrors((current) => ({ ...current, [deviceId]: "" }));
    setPollBlockedByDevice((current) => ({ ...current, [deviceId]: false }));
    try {
      const latest = await commandService.getCommand(commandId);
      updateCommand(deviceId, latest);
      if (["SUCCEEDED", "FAILED", "REJECTED"].includes(latest.executed_status)) {
        refreshDeviceSnapshot();
      }
    } catch (error) {
      setCommandCheckErrors((current) => ({ ...current, [deviceId]: getCommandErrorText(error) }));
    }
  };

  if (loading) {
    return <div className="p-6 text-sm text-slate-400">Đang tải catalog thiết bị từ Backend…</div>;
  }

  return (
    <div className="space-y-5 p-6">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 className="text-lg font-semibold text-white">Điều khiển thiết bị</h2>
          <p className="mt-1 text-xs leading-5 text-slate-500">
            Thiết bị dùng ID và trạng thái xác nhận từ Backend. Lệnh phải có kết quả từ Gateway trước khi trạng thái hiển thị được cập nhật.
          </p>
        </div>
        <div className="flex items-center gap-2">
          <span className="rounded-full border border-cyan-400/20 bg-cyan-400/10 px-2 py-1 text-[10px] font-semibold text-cyan-200">COMMAND API v1.0.0</span>
          <button
            type="button"
            onClick={refreshDeviceSnapshot}
            disabled={refreshing}
            className="rounded-lg border border-white/10 bg-white/5 px-3 py-2 text-xs text-slate-200 hover:bg-white/10 disabled:opacity-50"
          >
            {refreshing ? "Đang làm mới…" : "Làm mới trạng thái"}
          </button>
        </div>
      </div>

      {loadError && (
        <div role="alert" className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-red-400/20 bg-red-400/10 px-4 py-3 text-sm text-red-200">
          <span>{loadError}</span>
          <button type="button" onClick={refreshDeviceSnapshot} className="rounded-lg bg-white/10 px-3 py-1.5 text-xs hover:bg-white/15">Thử lại</button>
        </div>
      )}

      {gateways.length > 0 && (
        <section className="rounded-xl border border-white/5 bg-[#111b34] p-4">
          <h3 className="text-xs font-semibold text-slate-200">Kết nối Gateway</h3>
          <div className="mt-3 grid gap-2 sm:grid-cols-2 lg:grid-cols-3">
            {gateways.map((gateway) => {
              const status = getGatewayState(gateway);
              return (
                <div key={gateway.gateway_id} className="flex items-center justify-between gap-3 rounded-lg border border-white/5 bg-white/[0.02] px-3 py-2">
                  <div className="min-w-0">
                    <p className="truncate text-xs font-medium text-slate-200">{gateway.name}</p>
                    <p className="truncate font-mono text-[9px] text-slate-500">{gateway.gateway_id}</p>
                  </div>
                  <span className={`shrink-0 rounded-full border px-2 py-1 text-[9px] font-semibold ${status.style}`}>{status.label}</span>
                </div>
              );
            })}
          </div>
        </section>
      )}

      {devices.length === 0 ? (
        <div className="rounded-xl border border-white/5 bg-[#162040] px-4 py-10 text-center text-sm text-slate-400">
          Backend chưa có thiết bị trong catalog.
        </div>
      ) : (
        <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
          {devices.map((device) => (
            <BackendDeviceCard
              key={device.device_id}
              device={device}
              gateway={gatewayById[device.gateway_id]}
              command={commandsByDevice[device.device_id]}
              attempt={attemptsByDevice[device.device_id]}
              actionError={actionErrors[device.device_id]}
              commandCheckError={commandCheckErrors[device.device_id]}
              onRequest={handleRequestCommand}
              onRetrySameRequest={handleRetrySameRequest}
              onRefreshCommand={handleRefreshCommand}
              disabled={false}
              safetyNow={safetyNow}
            />
          ))}
        </div>
      )}

      <div className="rounded-xl border border-amber-400/15 bg-amber-400/[0.06] px-4 py-3 text-[11px] leading-5 text-amber-100/80">
        <strong className="text-amber-100">Lưu ý an toàn:</strong> HTTP 202 chỉ có nghĩa Backend đã nhận lệnh. PENDING/UNKNOWN không phải trạng thái thiết bị đã đổi. Khi phản hồi bị mất, chỉ đối soát bằng cùng request ID và payload; không gửi lại hành động dưới ID mới. Chỉ SUCCEEDED sau evidence mới làm mới trạng thái xác nhận từ GET /devices.
      </div>
    </div>
  );
}

function MockDeviceCard({ title, subtitle, device, loading, children }) {
  const online = device?.online !== false;
  return (
    <div className="flex flex-col gap-5 rounded-2xl border border-white/5 bg-[#162040] p-6">
      <div className="flex items-center justify-between">
        <div>
          <p className="text-xs uppercase tracking-wider text-slate-400">{title}</p>
          <p className="mt-0.5 font-semibold text-white">{subtitle}</p>
        </div>
        <span className={`rounded-full px-2 py-0.5 text-xs font-medium ${online ? "bg-green-500/20 text-green-400" : "bg-red-500/20 text-red-400"}`}>
          {online ? "Online" : "Offline"}
        </span>
      </div>
      {children}
      <div>
        <p className="mono mb-3 text-[10px] text-slate-500">
          Last updated: {device?.lastUpdated ? new Date(device.lastUpdated).toLocaleTimeString("vi-VN", { hour12: false }) : "—"} · Source: {device?.source || "—"}
        </p>
        {loading && <p role="status" className="mono animate-pulse py-2 text-center text-xs text-yellow-400">Processing…</p>}
        {!online && <p className="mb-2 text-xs text-red-400">Thiết bị ngoại tuyến, không thể điều khiển.</p>}
      </div>
    </div>
  );
}

function MockDevicesPage() {
  const [devices, setDevices] = useState([]);
  const [loading, setLoading] = useState(true);
  const [busyDevice, setBusyDevice] = useState(null);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [refreshKey, setRefreshKey] = useState(0);

  useEffect(() => {
    let isCurrent = true;
    deviceService.getAll()
      .then((result) => {
        if (!isCurrent) return;
        if (result?.success === false) throw new Error(result.error?.message || "Không thể tải danh sách thiết bị.");
        setDevices(Array.isArray(result?.data) ? result.data : []);
      })
      .catch((loadError) => {
        if (!isCurrent) return;
        setError(loadError instanceof Error ? loadError.message : "Không thể tải danh sách thiết bị.");
        setDevices([]);
      })
      .finally(() => { if (isCurrent) setLoading(false); });
    return () => { isCurrent = false; };
  }, [refreshKey]);

  const handleReloadDevices = () => { setLoading(true); setError(""); setRefreshKey((current) => current + 1); };
  const getDevice = (id) => devices.find((device) => device.deviceId === id);

  async function cmd(deviceId, action) {
    setBusyDevice(deviceId); setError(""); setNotice("");
    try {
      const result = await deviceService.sendCommand(deviceId, action, "manual");
      if (!result.success) throw new Error(result.error?.message || "Lệnh chưa được chấp nhận.");
      setDevices((current) => current.map((device) => device.deviceId === deviceId ? {
        ...device, status: result.data.status, source: "manual", lastUpdated: result.data.updatedAt || new Date().toISOString(),
      } : device));
      setNotice(result.data.message || "Lệnh đã được xử lý.");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Không thể điều khiển thiết bị.");
    } finally { setBusyDevice(null); }
  }

  const fan = getDevice("fan");
  const door = getDevice("door");
  const led = getDevice("warning_led");
  if (loading) return <div className="p-6 text-sm text-slate-400">Đang tải trạng thái thiết bị…</div>;

  return (
    <div className="space-y-4 p-6">
      {error && <div role="alert" className="flex items-center justify-between gap-3 rounded-xl border border-red-500/30 bg-red-500/10 px-4 py-3 text-sm text-red-300"><span>{error}</span><button onClick={handleReloadDevices} className="rounded-lg bg-white/10 px-3 py-1.5 hover:bg-white/15">Thử lại</button></div>}
      {notice && <div role="status" className="rounded-xl border border-cyan-500/30 bg-cyan-500/10 px-4 py-3 text-sm text-cyan-200">{notice}</div>}
      <div className="grid grid-cols-1 gap-5 md:grid-cols-2 xl:grid-cols-3">
        <MockDeviceCard title="Mini Fan" subtitle="Smart Ventilator" device={fan} loading={busyDevice === "fan"}>
          <div className="flex items-center justify-center py-4"><div className={`flex h-20 w-20 items-center justify-center rounded-full border-2 ${fan?.status === "on" ? "border-cyan-500/50 shadow-lg shadow-cyan-500/20" : "border-white/10"}`}><span className={`h-10 w-10 text-cyan-400 ${fan?.status === "on" ? "fan-spin" : ""}`}><FanIconLg /></span></div></div>
          <div className="flex items-center justify-between"><span className="text-sm font-medium text-slate-300">{fan?.status === "on" ? "Running" : "Stopped"}</span><button aria-label={fan?.status === "on" ? "Turn fan off" : "Turn fan on"} disabled={busyDevice !== null || !fan?.online} onClick={() => cmd("fan", fan?.status === "on" ? "turn_off" : "turn_on")} className={`relative h-6 w-12 rounded-full transition-colors disabled:opacity-50 ${fan?.status === "on" ? "bg-cyan-500" : "bg-slate-700"}`}><span className={`absolute top-0.5 h-5 w-5 rounded-full bg-white shadow transition-transform ${fan?.status === "on" ? "translate-x-6" : "translate-x-0.5"}`} /></button></div>
        </MockDeviceCard>
        <MockDeviceCard title="Smart Door" subtitle="Main Entrance" device={door} loading={busyDevice === "door"}>
          <div className="flex items-center justify-center py-4"><div className={`flex h-20 w-20 items-center justify-center rounded-full border-2 ${door?.status === "open" ? "border-yellow-500/50 shadow-lg shadow-yellow-500/20" : "border-white/10"}`}><span className={`h-10 w-10 ${door?.status === "open" ? "text-yellow-400" : "text-slate-400"}`}><DoorIconLg /></span></div></div>
          <div className="flex gap-2"><button disabled={busyDevice !== null || !door?.online} onClick={() => cmd("door", "open")} className={`flex-1 rounded-lg py-1.5 text-sm font-medium transition disabled:opacity-50 ${door?.status === "open" ? "border border-yellow-500/30 bg-yellow-500/20 text-yellow-400" : "bg-white/5 text-slate-300 hover:bg-white/10"}`}>OPEN</button><button disabled={busyDevice !== null || !door?.online} onClick={() => cmd("door", "close")} className={`flex-1 rounded-lg py-1.5 text-sm font-medium transition disabled:opacity-50 ${door?.status === "closed" ? "border border-green-500/30 bg-green-500/20 text-green-400" : "bg-white/5 text-slate-300 hover:bg-white/10"}`}>CLOSE</button></div>
        </MockDeviceCard>
        <MockDeviceCard title="Warning LED" subtitle="Alert Indicator" device={led} loading={busyDevice === "warning_led"}>
          <div className="flex items-center justify-center py-4"><div className={`flex h-20 w-20 items-center justify-center rounded-full border-2 ${led?.status === "on" ? "border-red-500/50 shadow-lg shadow-red-500/30" : "border-white/10"}`}><div className={`h-8 w-8 rounded-full ${led?.status === "on" ? "blink bg-red-500 shadow-lg shadow-red-500/50" : "bg-slate-700"}`} /></div></div>
          <div className="flex items-center justify-between"><span className="text-sm font-medium text-slate-300">{led?.status === "on" ? "Alerting" : "Inactive"}</span><button aria-label={led?.status === "on" ? "Turn warning LED off" : "Turn warning LED on"} disabled={busyDevice !== null || !led?.online} onClick={() => cmd("warning_led", led?.status === "on" ? "turn_off" : "turn_on")} className={`relative h-6 w-12 rounded-full transition-colors disabled:opacity-50 ${led?.status === "on" ? "bg-red-500" : "bg-slate-700"}`}><span className={`absolute top-0.5 h-5 w-5 rounded-full bg-white shadow transition-transform ${led?.status === "on" ? "translate-x-6" : "translate-x-0.5"}`} /></button></div>
        </MockDeviceCard>
      </div>
    </div>
  );
}

export default function DevicesPage() {
  return isDeviceCommandsApiEnabled ? <BackendDevicesPage /> : <MockDevicesPage />;
}
