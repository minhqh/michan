import { useEffect, useState } from "react";
import {
  ThermometerIcon,
  DropIcon,
  SunIcon,
  FanIcon,
  DoorIcon,
  LedIcon,
} from "../components/icons/Icons";
import EnvCard from "../components/common/EnvCard";
import DeviceBadge from "../components/common/DeviceBadge";
import { sensorService } from "../services/sensorService";
import { deviceService } from "../services/deviceService";
import {
  XAxis,
  YAxis,
  CartesianGrid,
  Tooltip,
  Legend,
  ResponsiveContainer,
  AreaChart,
  Area,
} from "recharts";

function formatTime(value) {
  if (!value) return "--:--:--";
  const date = new Date(value);
  return Number.isNaN(date.getTime())
    ? "--:--:--"
    : date.toLocaleTimeString("vi-VN", { hour12: false });
}

export default function DashboardPage() {
  const [sensors, setSensors] = useState(null);
  const [history, setHistory] = useState([]);
  const [devices, setDevices] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  useEffect(() => {
    let active = true;
    async function loadDashboard() {
      setLoading(true);
      setError("");
      try {
        const [sensorResult, historyResult, deviceResult] = await Promise.all([
          sensorService.getCurrent(),
          sensorService.getHistory("today"),
          deviceService.getAll(),
        ]);
        if (!active) return;
        setSensors(sensorResult.data);
        setHistory(historyResult.data || []);
        setDevices(deviceResult.data || []);
      } catch (err) {
        if (active)
          setError(
            err instanceof Error
              ? err.message
              : "Không thể tải dữ liệu Dashboard.",
          );
      } finally {
        if (active) setLoading(false);
      }
    }
    loadDashboard();
    return () => {
      active = false;
    };
  }, []);

  const deviceById = Object.fromEntries(
    devices.map((device) => [device.deviceId, device]),
  );
  const updated = formatTime(sensors?.updatedAt);
  const sensorOffline = sensors?.sensorStatus !== "online";

  return (
    <div className="p-6 space-y-6">
      {error && (
        <div
          role="alert"
          className="rounded-xl border border-red-500/30 bg-red-500/10 px-4 py-3 text-sm text-red-300 flex items-center justify-between gap-3"
        >
          <span>{error}</span>
          <button
            onClick={() => window.location.reload()}
            className="shrink-0 rounded-lg bg-white/10 px-3 py-1.5 hover:bg-white/15"
          >
            Thử tải lại
          </button>
        </div>
      )}
      {sensorOffline && !loading && (
        <div
          role="status"
          className="rounded-xl border border-yellow-500/30 bg-yellow-500/10 px-4 py-3 text-sm text-yellow-300"
        >
          Cảm biến đang ngoại tuyến hoặc chưa gửi dữ liệu hợp lệ.
        </div>
      )}

      {/* Environment cards */}
      <div className="grid grid-cols-3 gap-4">
        <EnvCard
          label="Temperature"
          value={loading ? "—" : (sensors?.temperature ?? "—")}
          unit="°C"
          icon={<ThermometerIcon />}
          status={
            loading
              ? "Đang tải"
              : sensorOffline
                ? "Offline"
                : sensors?.temperature > 32
                  ? "Cảnh báo cao"
                  : "Normal"
          }
          updated={updated}
          color="bg-orange-500"
        />
        <EnvCard
          label="Humidity"
          value={loading ? "—" : (sensors?.humidity ?? "—")}
          unit="%"
          icon={<DropIcon />}
          status={loading ? "Đang tải" : sensorOffline ? "Offline" : "Normal"}
          updated={updated}
          color="bg-blue-500"
        />
        <EnvCard
          label="Light Level"
          value={loading ? "—" : (sensors?.light ?? "—")}
          unit="lux"
          icon={<SunIcon />}
          status={loading ? "Đang tải" : sensorOffline ? "Offline" : "Normal"}
          updated={updated}
          color="bg-yellow-500"
        />
      </div>

      <div className="grid grid-cols-3 gap-4">
        {/* Chart */}
        <div className="col-span-2 rounded-2xl bg-[#162040] border border-white/5 p-5">
          <div className="flex items-center justify-between mb-4">
            <h3 className="text-sm font-semibold text-white">
              Environmental Monitoring
            </h3>
            <span className="text-[10px] mono text-slate-500 bg-white/5 px-2 py-1 rounded">
              Today · 24h
            </span>
          </div>
          {loading ? (
            <p className="h-[220px] flex items-center justify-center text-sm text-slate-400">
              Đang tải dữ liệu biểu đồ…
            </p>
          ) : history.length === 0 ? (
            <p className="h-[220px] flex items-center justify-center text-sm text-slate-400">
              Chưa có dữ liệu cảm biến.
            </p>
          ) : (
            <ResponsiveContainer width="100%" height={220}>
              <AreaChart
                data={history}
                margin={{ top: 0, right: 0, left: -20, bottom: 0 }}
              >
                <defs>
                  <linearGradient id="tempGrad" x1="0" y1="0" x2="0" y2="1">
                    <stop offset="5%" stopColor="#f97316" stopOpacity={0.3} />
                    <stop offset="95%" stopColor="#f97316" stopOpacity={0} />
                  </linearGradient>
                  <linearGradient id="humGrad" x1="0" y1="0" x2="0" y2="1">
                    <stop offset="5%" stopColor="#22d3ee" stopOpacity={0.3} />
                    <stop offset="95%" stopColor="#22d3ee" stopOpacity={0} />
                  </linearGradient>
                </defs>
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
                <Area
                  type="monotone"
                  dataKey="temp"
                  name="Temp °C"
                  stroke="#f97316"
                  fill="url(#tempGrad)"
                  strokeWidth={2}
                  dot={false}
                />
                <Area
                  type="monotone"
                  dataKey="hum"
                  name="Humidity %"
                  stroke="#22d3ee"
                  fill="url(#humGrad)"
                  strokeWidth={2}
                  dot={false}
                />
              </AreaChart>
            </ResponsiveContainer>
          )}
        </div>

        {/* Device status */}
        <div className="rounded-2xl bg-[#162040] border border-white/5 p-5 flex flex-col gap-3">
          <h3 className="text-sm font-semibold text-white mb-1">
            Device Status
          </h3>
          {loading ? (
            <p className="text-sm text-slate-400">Đang tải thiết bị…</p>
          ) : devices.length === 0 ? (
            <p className="text-sm text-slate-400">Chưa có thiết bị.</p>
          ) : (
            <>
              <DeviceBadge
                name="Mini Fan"
                state={deviceById.fan?.status === "on" ? "on" : "off"}
                icon={<FanIcon spin={deviceById.fan?.status === "on"} />}
              />
              <DeviceBadge
                name="Smart Door"
                state={deviceById.door?.status === "open" ? "open" : "closed"}
                icon={<DoorIcon />}
              />
              <DeviceBadge
                name="Warning LED"
                state={
                  deviceById.warning_led?.status === "on" ? "alert" : "normal"
                }
                icon={
                  <LedIcon active={deviceById.warning_led?.status === "on"} />
                }
              />
            </>
          )}
          <div className="mt-auto pt-3 border-t border-white/5">
            <p className="text-[10px] text-slate-500 mono">
              Auto-mode active · {devices.length} devices monitored
            </p>
          </div>
        </div>
      </div>

      {/* Light level bar */}
      <div className="rounded-2xl bg-[#162040] border border-white/5 p-5">
        <h3 className="text-sm font-semibold text-white mb-3">
          Light Level Trend
        </h3>
        {loading ? (
          <p className="h-16 text-sm text-slate-400">Đang tải…</p>
        ) : history.length === 0 ? (
          <p className="text-sm text-slate-400">Chưa có dữ liệu ánh sáng.</p>
        ) : (
          <div className="flex items-end gap-1 h-16">
            {history.map((item, index) => (
              <div
                key={`${item.time}-${index}`}
                className="flex-1 flex flex-col items-center gap-1"
              >
                <div
                  className="w-full rounded-sm transition-all"
                  style={{
                    height: `${(item.light / 1000) * 56}px`,
                    background: `rgba(34,211,238,${0.3 + (item.light / 1000) * 0.7})`,
                  }}
                ></div>
                <span className="text-[9px] text-slate-600 mono">
                  {item.time.slice(0, 2)}
                </span>
              </div>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}
