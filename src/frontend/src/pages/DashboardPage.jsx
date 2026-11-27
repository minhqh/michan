import { useEffect, useMemo, useState } from "react";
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
import { dashboardService } from "../services/dashboardService";
import { useRealtimeInvalidation } from "../hooks/useRealtimeInvalidation";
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

const GATEWAY_STATUS = {
  ONLINE: {
    label: "ĐANG KẾT NỐI",
    style: "border-emerald-400/20 bg-emerald-400/10 text-emerald-300",
  },
  OFFLINE: {
    label: "MẤT KẾT NỐI",
    style: "border-red-400/20 bg-red-400/10 text-red-300",
  },
  UNKNOWN: {
    label: "CHƯA XÁC ĐỊNH",
    style: "border-amber-400/20 bg-amber-400/10 text-amber-300",
  },
};

function formatDateTime(value) {
  if (!value) return "Chưa có ghi nhận";
  const date = new Date(value);
  return Number.isNaN(date.getTime())
    ? "Thời điểm không hợp lệ"
    : date.toLocaleString("vi-VN", { hour12: false });
}

function getLatestQuantity(sensors, key) {
  const candidates = sensors
    .map((sensor) => ({ sensor, quantity: sensor.quantities?.[key] }))
    .filter(({ quantity }) => quantity && typeof quantity === "object");

  candidates.sort((left, right) => {
    const leftTime = left.quantity.source?.measured_at
      ? new Date(left.quantity.source.measured_at).getTime()
      : Number.NEGATIVE_INFINITY;
    const rightTime = right.quantity.source?.measured_at
      ? new Date(right.quantity.source.measured_at).getTime()
      : Number.NEGATIVE_INFINITY;
    return rightTime - leftTime;
  });

  return candidates[0]?.quantity || null;
}

function toMockQuantity(value, unit, updatedAt) {
  if (value === null || value === undefined || !Number.isFinite(value))
    return null;
  return {
    value,
    unit,
    source: {
      event_id: "MOCK-EVENT",
      measured_at: updatedAt || null,
      received_at: updatedAt || null,
    },
    freshness: "MOCK",
    freshness_reason: null,
    quality: "MOCK",
    error: null,
  };
}

function getDashboardQuantity(snapshot, key) {
  if (!snapshot) return null;
  if (snapshot.source === "backend") {
    return getLatestQuantity(snapshot.latestSensors, key);
  }
  const legacyKeys = {
    temperature: ["temperature", "Cel"],
    humidity: ["humidity", "%"],
    light: ["light", "raw"],
    door_open: [null, "state"],
  };
  const [legacyKey, unit] = legacyKeys[key] || [];
  return legacyKey
    ? toMockQuantity(
        snapshot.mockSensors?.[legacyKey],
        unit,
        snapshot.mockSensors?.updatedAt,
      )
    : null;
}

function normalizeDevice(device, source) {
  if (source === "backend") return device;
  const typeMap = { fan: "FAN", door: "SERVO", warning_led: "LED" };
  const stateMap = { on: "ON", off: "OFF", open: "OPEN", closed: "CLOSED" };
  return {
    ...device,
    __mock: true,
    device_id: device.deviceId,
    type: typeMap[device.type] || device.type?.toUpperCase() || "DEVICE",
    confirmed_state: stateMap[device.status] || "UNKNOWN",
    last_updated: device.lastUpdated || null,
    gateway_id: null,
    led_alert: null,
  };
}

function GatewayCard({ gateway }) {
  const status =
    GATEWAY_STATUS[gateway.connection?.status] || GATEWAY_STATUS.UNKNOWN;
  return (
    <article className="rounded-xl border border-white/10 bg-white/[0.025] p-4">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <p className="font-medium text-slate-100">{gateway.name}</p>
          <p className="mt-1 text-[10px] text-slate-500">
            ID: {gateway.gateway_id}
          </p>
        </div>
        <span
          className={`rounded-full border px-2 py-1 text-[10px] font-semibold ${status.style}`}
        >
          {status.label}
        </span>
      </div>
      <div className="mt-3 space-y-1 text-[10px] text-slate-500">
        <p>
          Lần quan sát Gateway gần nhất:{" "}
          {formatDateTime(gateway.connection?.last_seen)}
        </p>
        <p>
          Thời điểm quan sát trạng thái:{" "}
          {formatDateTime(gateway.connection?.observed_at)}
        </p>
      </div>
    </article>
  );
}

function DeviceIcon({ type, active }) {
  if (type === "FAN") return <FanIcon spin={active} />;
  if (type === "SERVO") return <DoorIcon />;
  if (type === "LED") return <LedIcon active={active} />;
  return <span className="text-xs text-slate-400">DEV</span>;
}

export default function DashboardPage() {
  const [snapshot, setSnapshot] = useState(null);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [error, setError] = useState(null);
  const [refreshKey, setRefreshKey] = useState(0);

  // Realtime events invalidate the snapshot; HTTP remains the source of truth.
  useRealtimeInvalidation(
    [
      "sensor.updated",
      "gateway.connection_changed",
      "device.updated",
      "command.updated",
    ],
    () => {
      setError("");
      setRefreshing(true);
      setRefreshKey((current) => current + 1);
    },
  );

  useEffect(() => {
    const controller = new AbortController();
    let active = true;

    // Deferring by one task avoids issuing a duplicate development request
    // during React StrictMode's immediate setup/cleanup check.
    const loadTimer = window.setTimeout(() => {
      dashboardService
        .getSnapshot({ signal: controller.signal })
        .then((result) => {
          if (!active) return;
          setSnapshot(result);
          setError("");
        })
        .catch((loadError) => {
          if (!active || loadError?.code === "REQUEST_ABORTED") return;
          setError({
            message:
              loadError instanceof Error
                ? loadError.message
                : "Không thể tải dữ liệu Dashboard.",
            status: loadError?.status || null,
            code: loadError?.code || null,
            requestId: loadError?.requestId || null,
            retryAfter: loadError?.retryAfter || null,
          });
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

  const gateways = snapshot?.gateways || [];
  const devices = useMemo(
    () =>
      (snapshot?.devices || []).map((device) =>
        normalizeDevice(device, snapshot?.source),
      ),
    [snapshot],
  );
  const gatewayById = useMemo(
    () =>
      Object.fromEntries(
        gateways.map((gateway) => [gateway.gateway_id, gateway]),
      ),
    [gateways],
  );

  const temperature = getDashboardQuantity(snapshot, "temperature");
  const humidity = getDashboardQuantity(snapshot, "humidity");
  const light = getDashboardQuantity(snapshot, "light");
  const door = getDashboardQuantity(snapshot, "door_open");
  const isMock = snapshot?.source === "mock";

  function handleRefresh() {
    setError("");
    setRefreshing(true);
    setRefreshKey((current) => current + 1);
  }

  return (
    <div className="space-y-6 p-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-lg font-semibold text-white">
            Tổng quan ngôi nhà
          </h2>
          <p className="mt-1 text-xs text-slate-500">
            {snapshot?.source === "backend"
              ? `Backend đánh giá snapshot lúc ${formatDateTime(snapshot.evaluatedAt)}`
              : "Dữ liệu đang ở chế độ mô phỏng."}
          </p>
        </div>
        <div className="flex items-center gap-3">
          {snapshot && (
            <span
              className={`rounded-full border px-2 py-1 text-[10px] ${isMock ? "border-cyan-400/20 bg-cyan-400/10 text-cyan-200" : "border-emerald-400/20 bg-emerald-400/10 text-emerald-200"}`}
            >
              {isMock ? "MOCK DATA" : "BACKEND API v1.0.0"}
            </span>
          )}
          <button
            type="button"
            onClick={handleRefresh}
            disabled={loading || refreshing}
            className="rounded-lg border border-white/10 bg-white/5 px-3 py-2 text-xs text-slate-200 transition hover:bg-white/10 disabled:cursor-not-allowed disabled:opacity-50"
          >
            {refreshing ? "Đang làm mới…" : "Làm mới dữ liệu"}
          </button>
        </div>
      </div>

      {error && (
        <div
          role="alert"
          className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-red-500/30 bg-red-500/10 px-4 py-3 text-sm text-red-200"
        >
          <div>
            <p>{error.message}</p>
            {(error.status ||
              error.code ||
              error.requestId ||
              error.retryAfter) && (
              <p className="mt-1 text-[10px] text-red-200/70">
                {[
                  error.status ? `HTTP ${error.status}` : null,
                  error.code,
                  error.requestId ? `Request ID: ${error.requestId}` : null,
                  error.retryAfter ? `Thử lại sau ${error.retryAfter}s` : null,
                ]
                  .filter(Boolean)
                  .join(" · ")}
              </p>
            )}
            {snapshot && (
              <p className="mt-1 text-xs text-red-200/70">
                Đang giữ snapshot tải thành công lúc{" "}
                {formatDateTime(snapshot.fetchedAt)}; timestamp đo gốc không bị
                thay đổi.
              </p>
            )}
          </div>
          <button
            type="button"
            onClick={handleRefresh}
            className="shrink-0 rounded-lg bg-white/10 px-3 py-1.5 hover:bg-white/15"
          >
            Thử lại
          </button>
        </div>
      )}

      {loading && !snapshot ? (
        <div className="rounded-2xl border border-white/5 bg-[#162040] p-8 text-center text-sm text-slate-400">
          Đang tải Gateway, thiết bị và số đo mới nhất…
        </div>
      ) : (
        <>
          <section className="space-y-3">
            <div className="flex items-center justify-between gap-2">
              <h3 className="text-sm font-semibold text-white">
                Môi trường & cảm biến
              </h3>
              {snapshot?.source === "backend" && (
                <span className="text-[10px] text-slate-500">
                  Ngưỡng freshness: {snapshot.maxSensorAgeSeconds}s
                </span>
              )}
            </div>
            <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4">
              <EnvCard
                label="Nhiệt độ"
                quantity={temperature}
                mockValue={snapshot?.mockSensors?.temperature}
                mockUnit="°C"
                isMock={isMock}
                description="DHT11 · temperature"
                icon={<ThermometerIcon />}
                color="bg-orange-500"
              />
              <EnvCard
                label="Độ ẩm"
                quantity={humidity}
                mockValue={snapshot?.mockSensors?.humidity}
                mockUnit="%"
                isMock={isMock}
                description="DHT11 · humidity"
                icon={<DropIcon />}
                color="bg-blue-500"
              />
              <EnvCard
                label="Ánh sáng"
                quantity={light}
                mockValue={snapshot?.mockSensors?.light}
                mockUnit="raw"
                isMock={isMock}
                description="LDR · raw (không phải lux)"
                icon={<SunIcon />}
                color="bg-yellow-500"
              />
              <EnvCard
                label="Cảm biến cửa"
                quantity={door}
                mockValue={null}
                mockUnit="state"
                isMock={isMock}
                description="REED · state (0/1), giữ nguyên giá trị gốc"
                icon={<DoorIcon />}
                color="bg-violet-500"
              />
            </div>
          </section>

          <section className="space-y-3">
            <h3 className="text-sm font-semibold text-white">
              Kết nối Gateway
            </h3>
            {!snapshot ? (
              <div className="rounded-xl border border-white/10 bg-white/[0.025] p-4 text-xs text-slate-400">
                Chưa có snapshot Dashboard để xác định trạng thái Gateway.
              </div>
            ) : isMock ? (
              <div className="rounded-xl border border-cyan-400/20 bg-cyan-400/5 p-4 text-xs text-cyan-100">
                Mock API chưa mô phỏng trạng thái kết nối Gateway. Không suy ra
                Gateway ONLINE từ dữ liệu mô phỏng của cảm biến hoặc thiết bị.
              </div>
            ) : gateways.length === 0 ? (
              <div className="rounded-xl border border-white/10 bg-white/[0.025] p-4 text-xs text-slate-400">
                Backend chưa trả Gateway nào trong catalog.
              </div>
            ) : (
              <div className="grid grid-cols-1 gap-3 lg:grid-cols-2">
                {gateways.map((gateway) => (
                  <GatewayCard key={gateway.gateway_id} gateway={gateway} />
                ))}
              </div>
            )}
          </section>

          <section className="space-y-3">
            <div className="flex items-center justify-between gap-2">
              <h3 className="text-sm font-semibold text-white">
                Trạng thái thiết bị
              </h3>
              <span className="text-[10px] text-slate-500">
                {devices.length} thiết bị trong catalog
              </span>
            </div>
            {!snapshot ? (
              <div className="rounded-xl border border-white/10 bg-white/[0.025] p-4 text-xs text-slate-400">
                Chưa có snapshot Dashboard để hiển thị thiết bị.
              </div>
            ) : devices.length === 0 ? (
              <div className="rounded-xl border border-white/10 bg-white/[0.025] p-4 text-xs text-slate-400">
                Chưa có thiết bị trong catalog.
              </div>
            ) : (
              <div className="grid grid-cols-1 gap-3 lg:grid-cols-2">
                {devices.map((device) => {
                  const active =
                    device.confirmed_state === "ON" ||
                    device.confirmed_state === "OPEN";
                  return (
                    <div
                      key={device.device_id}
                      className="flex gap-3 rounded-xl border border-white/10 bg-[#162040] p-4"
                    >
                      <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-white/5 text-cyan-300">
                        <DeviceIcon type={device.type} active={active} />
                      </div>
                      <div className="min-w-0 flex-1">
                        <DeviceBadge
                          device={device}
                          gateway={gatewayById[device.gateway_id]}
                        />
                      </div>
                    </div>
                  );
                })}
              </div>
            )}
          </section>

          {/* {isMock ? (
            <section className="rounded-2xl border border-white/5 bg-[#162040] p-5">
              <div className="mb-4 flex items-center justify-between gap-2">
                <h3 className="text-sm font-semibold text-white">
                  Environmental Monitoring
                </h3>
                <span className="rounded bg-white/5 px-2 py-1 text-[10px] text-cyan-200">
                  MOCK · Today
                </span>
              </div>
              {(snapshot.mockHistory || []).length === 0 ? (
                <p className="flex h-[220px] items-center justify-center text-sm text-slate-400">
                  Chưa có dữ liệu mô phỏng.
                </p>
              ) : (
                <ResponsiveContainer width="100%" height={220}>
                  <AreaChart
                    data={snapshot.mockHistory}
                    margin={{ top: 0, right: 0, left: -20, bottom: 0 }}
                  >
                    <defs>
                      <linearGradient id="tempGrad" x1="0" y1="0" x2="0" y2="1">
                        <stop
                          offset="5%"
                          stopColor="#f97316"
                          stopOpacity={0.3}
                        />
                        <stop
                          offset="95%"
                          stopColor="#f97316"
                          stopOpacity={0}
                        />
                      </linearGradient>
                      <linearGradient id="humGrad" x1="0" y1="0" x2="0" y2="1">
                        <stop
                          offset="5%"
                          stopColor="#22d3ee"
                          stopOpacity={0.3}
                        />
                        <stop
                          offset="95%"
                          stopColor="#22d3ee"
                          stopOpacity={0}
                        />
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
            </section>
          ) : (
            <section className="rounded-xl border border-dashed border-white/10 bg-white/[0.02] p-4">
              <h3 className="text-sm font-semibold text-slate-200">
                Lịch sử đo và biểu đồ
              </h3>
              <p className="mt-1 text-xs leading-5 text-slate-500">
                Phần lịch sử cảm biến Backend sẽ được tích hợp ở Giai đoạn 3
                bằng API sensor-logs. Dashboard không trộn biểu đồ Mock với
                snapshot Backend.
              </p>
            </section>
          )} */}
        </>
      )}
    </div>
  );
}
