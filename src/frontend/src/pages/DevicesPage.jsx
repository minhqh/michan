import { useEffect, useState } from "react";
import { FanIconLg, DoorIconLg } from "../components/icons/Icons";
import { deviceService } from "../services/deviceService";

function DeviceCard({ title, subtitle, device, loading, children }) {
  const online = device?.online !== false;
  return (
    <div className="rounded-2xl bg-[#162040] border border-white/5 p-6 flex flex-col gap-5">
      <div className="flex items-center justify-between">
        <div>
          <p className="text-xs text-slate-400 uppercase tracking-wider">
            {title}
          </p>
          <p className="text-white font-semibold mt-0.5">{subtitle}</p>
        </div>
        <span
          className={`text-xs px-2 py-0.5 rounded-full font-medium ${online ? "bg-green-500/20 text-green-400" : "bg-red-500/20 text-red-400"}`}
        >
          {online ? "Online" : "Offline"}
        </span>
      </div>
      {children}
      <div>
        <p className="text-[10px] text-slate-500 mono mb-3">
          Last updated:{" "}
          {device?.lastUpdated
            ? new Date(device.lastUpdated).toLocaleTimeString("vi-VN", {
                hour12: false,
              })
            : "—"}{" "}
          · Source: {device?.source || "—"}
        </p>
        {loading ? (
          <p
            role="status"
            className="text-xs text-yellow-400 mono animate-pulse text-center py-2"
          >
            Processing…
          </p>
        ) : null}
        {!online && (
          <p className="text-xs text-red-400 mb-2">
            Thiết bị ngoại tuyến, không thể điều khiển.
          </p>
        )}
      </div>
    </div>
  );
}

export default function DevicesPage() {
  const [devices, setDevices] = useState([]);
  const [loading, setLoading] = useState(true);
  const [busyDevice, setBusyDevice] = useState(null);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  const [refreshKey, setRefreshKey] = useState(0);

  useEffect(() => {
    let isCurrent = true;

    deviceService
      .getAll()
      .then((result) => {
        if (!isCurrent) return;
        if (result?.success === false) {
          throw new Error(
            result.error?.message || "Không thể tải danh sách thiết bị.",
          );
        }
        const data = Array.isArray(result?.data) ? result.data : [];
        setDevices(data);
      })
      .catch((loadError) => {
        if (!isCurrent) return;
        setError(
          loadError instanceof Error
            ? loadError.message
            : "Không thể tải danh sách thiết bị.",
        );
        setDevices([]);
      })
      .finally(() => {
        if (isCurrent) setLoading(false);
      });

    return () => {
      isCurrent = false;
    };
  }, [refreshKey]);

  function handleReloadDevices() {
    setLoading(true);
    setError("");
    setRefreshKey((current) => current + 1);
  }

  const getDevice = (id) => devices.find((device) => device.deviceId === id);

  async function cmd(deviceId, action) {
    setBusyDevice(deviceId);
    setError("");
    setNotice("");
    try {
      const result = await deviceService.sendCommand(
        deviceId,
        action,
        "manual",
      );
      if (!result.success)
        throw new Error(result.error?.message || "Lệnh chưa được chấp nhận.");
      setDevices((current) =>
        current.map((device) =>
          device.deviceId === deviceId
            ? {
                ...device,
                status: result.data.status,
                source: "manual",
                lastUpdated: result.data.updatedAt || new Date().toISOString(),
              }
            : device,
        ),
      );
      setNotice(result.data.message || "Lệnh đã được xử lý.");
    } catch (err) {
      setError(
        err instanceof Error ? err.message : "Không thể điều khiển thiết bị.",
      );
    } finally {
      setBusyDevice(null);
    }
  }

  const fan = getDevice("fan");
  const door = getDevice("door");
  const led = getDevice("warning_led");

  if (loading)
    return (
      <div className="p-6 text-sm text-slate-400">
        Đang tải trạng thái thiết bị…
      </div>
    );

  return (
    <div className="p-6 space-y-4">
      {error && (
        <div
          role="alert"
          className="rounded-xl border border-red-500/30 bg-red-500/10 px-4 py-3 text-sm text-red-300 flex items-center justify-between gap-3"
        >
          <span>{error}</span>
          <button
            onClick={handleReloadDevices}
            className="rounded-lg bg-white/10 px-3 py-1.5 hover:bg-white/15"
          >
            Thử lại
          </button>
        </div>
      )}
      {notice && (
        <div
          role="status"
          className="rounded-xl border border-cyan-500/30 bg-cyan-500/10 px-4 py-3 text-sm text-cyan-200"
        >
          {notice}
        </div>
      )}
      <div className="grid grid-cols-3 gap-5">
        <DeviceCard
          title="Mini Fan"
          subtitle="Smart Ventilator"
          device={fan}
          loading={busyDevice === "fan"}
        >
          <div className="flex items-center justify-center py-4">
            <div
              className={`w-20 h-20 rounded-full border-2 flex items-center justify-center ${fan?.status === "on" ? "border-cyan-500/50 shadow-lg shadow-cyan-500/20" : "border-white/10"}`}
            >
              <span
                className={`w-10 h-10 text-cyan-400 ${fan?.status === "on" ? "fan-spin" : ""}`}
              >
                <FanIconLg />
              </span>
            </div>
          </div>
          <div className="flex items-center justify-between">
            <span className="text-sm text-slate-300 font-medium">
              {fan?.status === "on" ? "Running" : "Stopped"}
            </span>
            <button
              aria-label={fan?.status === "on" ? "Turn fan off" : "Turn fan on"}
              disabled={busyDevice !== null || !fan?.online}
              onClick={() =>
                cmd("fan", fan?.status === "on" ? "turn_off" : "turn_on")
              }
              className={`relative w-12 h-6 rounded-full transition-colors duration-300 disabled:opacity-50 ${fan?.status === "on" ? "bg-cyan-500" : "bg-slate-700"}`}
            >
              <span
                className={`absolute top-0.5 w-5 h-5 rounded-full bg-white shadow transition-transform duration-300 ${fan?.status === "on" ? "translate-x-6" : "translate-x-0.5"}`}
              ></span>
            </button>
          </div>
        </DeviceCard>

        <DeviceCard
          title="Smart Door"
          subtitle="Main Entrance"
          device={door}
          loading={busyDevice === "door"}
        >
          <div className="flex items-center justify-center py-4">
            <div
              className={`w-20 h-20 rounded-full border-2 flex items-center justify-center ${door?.status === "open" ? "border-yellow-500/50 shadow-lg shadow-yellow-500/20" : "border-white/10"}`}
            >
              <span
                className={`w-10 h-10 ${door?.status === "open" ? "text-yellow-400" : "text-slate-400"}`}
              >
                <DoorIconLg />
              </span>
            </div>
          </div>
          <div className="flex gap-2">
            <button
              disabled={busyDevice !== null || !door?.online}
              onClick={() => cmd("door", "open")}
              className={`flex-1 py-1.5 rounded-lg text-sm font-medium transition disabled:opacity-50 ${door?.status === "open" ? "bg-yellow-500/20 text-yellow-400 border border-yellow-500/30" : "bg-white/5 text-slate-300 hover:bg-white/10"}`}
            >
              OPEN
            </button>
            <button
              disabled={busyDevice !== null || !door?.online}
              onClick={() => cmd("door", "close")}
              className={`flex-1 py-1.5 rounded-lg text-sm font-medium transition disabled:opacity-50 ${door?.status === "closed" ? "bg-green-500/20 text-green-400 border border-green-500/30" : "bg-white/5 text-slate-300 hover:bg-white/10"}`}
            >
              CLOSE
            </button>
          </div>
        </DeviceCard>

        <DeviceCard
          title="Warning LED"
          subtitle="Alert Indicator"
          device={led}
          loading={busyDevice === "warning_led"}
        >
          <div className="flex items-center justify-center py-4">
            <div
              className={`w-20 h-20 rounded-full border-2 flex items-center justify-center ${led?.status === "on" ? "border-red-500/50 shadow-lg shadow-red-500/30" : "border-white/10"}`}
            >
              <div
                className={`w-8 h-8 rounded-full ${led?.status === "on" ? "bg-red-500 blink shadow-lg shadow-red-500/50" : "bg-slate-700"}`}
              ></div>
            </div>
          </div>
          <div className="flex items-center justify-between">
            <span className="text-sm text-slate-300 font-medium">
              {led?.status === "on" ? "Alerting" : "Inactive"}
            </span>
            <button
              aria-label={
                led?.status === "on"
                  ? "Turn warning LED off"
                  : "Turn warning LED on"
              }
              disabled={busyDevice !== null || !led?.online}
              onClick={() =>
                cmd(
                  "warning_led",
                  led?.status === "on" ? "turn_off" : "turn_on",
                )
              }
              className={`relative w-12 h-6 rounded-full transition-colors duration-300 disabled:opacity-50 ${led?.status === "on" ? "bg-red-500" : "bg-slate-700"}`}
            >
              <span
                className={`absolute top-0.5 w-5 h-5 rounded-full bg-white shadow transition-transform duration-300 ${led?.status === "on" ? "translate-x-6" : "translate-x-0.5"}`}
              ></span>
            </button>
          </div>
        </DeviceCard>
      </div>
    </div>
  );
}
