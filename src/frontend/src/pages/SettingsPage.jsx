import { useEffect, useState } from "react";
import { settingsService } from "../services/settingsService";

const defaultSettings = {
  operationMode: "home",
  temperatureThreshold: 32,
  voice: { language: "vi-VN", ttsEnabled: true },
  notifications: {
    temperatureAlerts: true,
    securityEvents: true,
    deviceOffline: true,
    aiRecommendations: true,
  },
};

function normalizeSettings(value = {}) {
  return {
    ...defaultSettings,
    ...value,
    temperatureThreshold: Number(
      value.temperatureThreshold ?? defaultSettings.temperatureThreshold,
    ),
    voice: { ...defaultSettings.voice, ...(value.voice || {}) },
    notifications: {
      ...defaultSettings.notifications,
      ...(value.notifications || {}),
    },
  };
}

function hasCompleteSettings(value) {
  return Boolean(
    value &&
    typeof value === "object" &&
    "operationMode" in value &&
    "temperatureThreshold" in value &&
    value.voice &&
    "ttsEnabled" in value.voice &&
    value.notifications &&
    Object.keys(defaultSettings.notifications).every(
      (key) => key in value.notifications,
    ),
  );
}

function settingsEqual(left, right) {
  return (
    JSON.stringify(normalizeSettings(left)) ===
    JSON.stringify(normalizeSettings(right))
  );
}

const notificationOptions = [
  {
    key: "temperatureAlerts",
    label: "Cảnh báo nhiệt độ",
    description: "Thông báo khi nhiệt độ vượt ngưỡng đã cấu hình.",
  },
  {
    key: "securityEvents",
    label: "Sự kiện an ninh",
    description: "Thông báo khi cửa mở hoặc có sự kiện an ninh.",
  },
  {
    key: "deviceOffline",
    label: "Thiết bị ngoại tuyến",
    description: "Thông báo khi cảm biến hoặc thiết bị mất kết nối.",
  },
  {
    key: "aiRecommendations",
    label: "Đề xuất từ Mi-chan",
    description: "Hiển thị gợi ý hành động dựa trên dữ liệu hệ thống.",
  },
];

function Toggle({ checked, onChange, label, disabled = false }) {
  return (
    <button
      type="button"
      role="switch"
      aria-checked={checked}
      aria-label={label}
      disabled={disabled}
      onClick={() => onChange(!checked)}
      className={`relative inline-flex h-6 w-11 shrink-0 items-center rounded-full transition-colors focus:outline-none focus:ring-2 focus:ring-cyan-500/50 disabled:cursor-not-allowed disabled:opacity-50 ${checked ? "bg-cyan-500" : "bg-slate-600"}`}
    >
      <span
        className={`inline-block h-4 w-4 transform rounded-full bg-white shadow transition-transform ${checked ? "translate-x-6" : "translate-x-1"}`}
      />
    </button>
  );
}

export default function SettingsPage() {
  const [settings, setSettings] = useState(defaultSettings);
  const [savedSettings, setSavedSettings] = useState(defaultSettings);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [refreshKey, setRefreshKey] = useState(0);

  useEffect(() => {
    let isCurrent = true;

    settingsService
      .get()
      .then((result) => {
        if (!isCurrent) return;
        if (result?.success === false) {
          throw new Error(result.error?.message || "Không thể tải cấu hình.");
        }
        if (!result?.data || typeof result.data !== "object") {
          throw new Error("Dữ liệu cấu hình trả về không đúng định dạng.");
        }
        const loadedSettings = normalizeSettings(result.data);
        setSettings(loadedSettings);
        setSavedSettings(loadedSettings);
      })
      .catch((loadError) => {
        if (!isCurrent) return;
        setError(
          loadError instanceof Error
            ? loadError.message
            : "Đã xảy ra lỗi khi tải cấu hình.",
        );
      })
      .finally(() => {
        if (isCurrent) setLoading(false);
      });

    return () => {
      isCurrent = false;
    };
  }, [refreshKey]);

  function handleReloadSettings() {
    setLoading(true);
    setError("");
    setRefreshKey((current) => current + 1);
  }

  function updateTopLevel(key, value) {
    setSettings((current) => ({ ...current, [key]: value }));
    setNotice("");
  }

  function updateNested(group, key, value) {
    setSettings((current) => ({
      ...current,
      [group]: { ...current[group], [key]: value },
    }));
    setNotice("");
  }

  async function saveSettings() {
    if (loading || saving || !hasChanges) return;

    const submittedSettings = normalizeSettings(settings);
    setSaving(true);
    setError("");
    setNotice("");

    try {
      const updateResult = await settingsService.update(submittedSettings);
      if (updateResult?.success === false) {
        throw new Error(
          updateResult.error?.message || "Không thể lưu cấu hình.",
        );
      }

      // Prefer the complete response from PUT. If the server returns an empty
      // or partial body (for example HTTP 204), read settings back to verify.
      let persistedData = hasCompleteSettings(updateResult?.data)
        ? updateResult.data
        : null;

      if (!persistedData) {
        const verificationResult = await settingsService.get();
        if (
          verificationResult?.success === false ||
          !hasCompleteSettings(verificationResult?.data)
        ) {
          throw new Error(
            verificationResult?.error?.message ||
              "Cấu hình đã gửi nhưng chưa thể xác minh dữ liệu đã được lưu. Hãy thử lại.",
          );
        }
        persistedData = verificationResult.data;
      }

      const confirmedSettings = normalizeSettings(persistedData);
      if (!settingsEqual(confirmedSettings, submittedSettings)) {
        throw new Error(
          "Dữ liệu đọc lại không khớp với cấu hình vừa lưu. Vui lòng thử lại.",
        );
      }

      setSettings(confirmedSettings);
      setSavedSettings(confirmedSettings);
      setNotice("Cấu hình đã được lưu và xác minh thành công.");
    } catch (saveError) {
      setError(
        saveError instanceof Error
          ? saveError.message
          : "Đã xảy ra lỗi khi lưu cấu hình.",
      );
    } finally {
      setSaving(false);
    }
  }

  const hasChanges = !settingsEqual(settings, savedSettings);

  const cardClass =
    "rounded-2xl bg-[#162040] border border-white/5 p-5 space-y-4";
  const headingClass = "text-sm font-semibold text-white";

  return (
    <div className="p-6 space-y-5 max-w-3xl">
      <div>
        <h2 className="text-base font-semibold text-white">Cài đặt hệ thống</h2>
        <p className="text-xs text-slate-500 mt-1">
          Quản lý chế độ hoạt động, ngưỡng cảnh báo và tùy chọn trợ lý giọng
          nói.
        </p>
      </div>

      {error && (
        <div
          role="alert"
          className="rounded-xl border border-red-500/30 bg-red-500/10 px-4 py-3 flex items-center justify-between gap-3"
        >
          <p className="text-sm text-red-300">{error}</p>
          <button
            type="button"
            onClick={handleReloadSettings}
            disabled={loading}
            className="text-xs text-red-200 underline disabled:opacity-50"
          >
            Tải lại
          </button>
        </div>
      )}
      {notice && (
        <div
          role="status"
          className="rounded-xl border border-green-500/30 bg-green-500/10 px-4 py-3 text-sm text-green-300"
        >
          ✓ {notice}
        </div>
      )}

      <div className="rounded-2xl bg-[#162040] border border-white/5 p-5 flex items-center gap-4">
        <div className="w-14 h-14 rounded-2xl bg-gradient-to-br from-cyan-400 to-blue-600 flex items-center justify-center text-xl font-bold text-white">
          M
        </div>
        <div>
          <p className="font-semibold text-white">Quản trị viên Mi-chan</p>
          <p className="text-xs text-slate-400 mt-0.5">
            Cấu hình ứng dụng nhà thông minh
          </p>
        </div>
        <span className="ml-auto text-[10px] text-cyan-400 border border-cyan-500/20 bg-cyan-500/10 rounded-full px-2.5 py-1">
          Admin
        </span>
      </div>

      <section className={cardClass}>
        <div>
          <h3 className={headingClass}>Chế độ hoạt động</h3>
          <p className="text-xs text-slate-500 mt-1">
            Chọn trạng thái sử dụng nhà để Backend/Rule Engine áp dụng các quy
            tắc tương ứng.
          </p>
        </div>
        <div className="grid grid-cols-2 gap-3">
          {[
            { value: "home", label: "🏠 Home Mode", detail: "Có người ở nhà" },
            {
              value: "away",
              label: "🚪 Away Mode",
              detail: "Nhà đang vắng người",
            },
          ].map((mode) => (
            <button
              key={mode.value}
              type="button"
              disabled={loading || saving}
              onClick={() => updateTopLevel("operationMode", mode.value)}
              aria-pressed={settings.operationMode === mode.value}
              className={`py-3 px-3 rounded-xl border text-left transition disabled:opacity-50 ${settings.operationMode === mode.value ? "border-cyan-500/50 bg-cyan-500/15 text-cyan-400" : "border-white/10 text-slate-400 hover:border-white/20"}`}
            >
              <span className="block text-sm font-semibold">{mode.label}</span>
              <span className="block text-[10px] mt-1 opacity-70">
                {mode.detail}
              </span>
            </button>
          ))}
        </div>
      </section>

      <section className={cardClass}>
        <div className="flex items-start justify-between gap-3">
          <div>
            <h3 className={headingClass}>Ngưỡng cảnh báo nhiệt độ</h3>
            <p className="text-xs text-slate-500 mt-1">
              Tạo cảnh báo khi nhiệt độ vượt quá ngưỡng này.
            </p>
          </div>
          <span className="mono text-cyan-400 font-bold text-lg whitespace-nowrap">
            {settings.temperatureThreshold}°C
          </span>
        </div>
        <input
          type="range"
          min={20}
          max={40}
          step={1}
          value={settings.temperatureThreshold}
          disabled={loading || saving}
          onChange={(event) =>
            updateTopLevel("temperatureThreshold", Number(event.target.value))
          }
          aria-label="Ngưỡng cảnh báo nhiệt độ"
          className="w-full accent-cyan-500 disabled:opacity-50"
        />
        <div className="flex justify-between text-[10px] text-slate-500">
          <span>20°C</span>
          <span>40°C</span>
        </div>
      </section>

      <section className={cardClass}>
        <div>
          <h3 className={headingClass}>Voice Assistant</h3>
          <p className="text-xs text-slate-500 mt-1">
            Tùy chọn nhận diện và phản hồi bằng giọng nói.
          </p>
        </div>
        <div className="flex items-center justify-between gap-4">
          <div>
            <p className="text-sm text-slate-200">Ngôn ngữ nhận diện</p>
            <p className="text-[10px] text-slate-500 mt-0.5">
              Ngôn ngữ được cấu hình cho Speech Recognition
            </p>
          </div>
          <span className="mono text-xs bg-[#0f1629] px-3 py-1.5 rounded-lg text-cyan-400 border border-cyan-500/20">
            {settings.voice.language}
          </span>
        </div>
        <div className="flex items-center justify-between gap-4 border-t border-white/5 pt-3">
          <div>
            <p className="text-sm text-slate-200">
              Phản hồi bằng giọng nói (TTS)
            </p>
            <p className="text-[10px] text-slate-500 mt-0.5">
              Mi-chan đọc câu trả lời sau khi xử lý câu lệnh.
            </p>
          </div>
          <Toggle
            checked={settings.voice.ttsEnabled}
            onChange={(value) => updateNested("voice", "ttsEnabled", value)}
            label="Bật phản hồi bằng giọng nói"
            disabled={loading || saving}
          />
        </div>
      </section>

      <section className={cardClass}>
        <div>
          <h3 className={headingClass}>Thông báo</h3>
          <p className="text-xs text-slate-500 mt-1">
            Bật hoặc tắt từng nhóm thông báo của hệ thống.
          </p>
        </div>
        {notificationOptions.map((option) => (
          <div
            key={option.key}
            className="flex items-center justify-between gap-4 border-t border-white/5 pt-3 first:border-0 first:pt-0"
          >
            <div>
              <p className="text-sm text-slate-200">{option.label}</p>
              <p className="text-[10px] text-slate-500 mt-0.5">
                {option.description}
              </p>
            </div>
            <Toggle
              checked={Boolean(settings.notifications[option.key])}
              onChange={(value) =>
                updateNested("notifications", option.key, value)
              }
              label={option.label}
              disabled={loading || saving}
            />
          </div>
        ))}
      </section>

      <div className="flex flex-wrap items-center justify-between gap-3">
        <p
          className={`text-xs ${hasChanges ? "text-amber-300" : "text-slate-500"}`}
          aria-live="polite"
        >
          {loading
            ? "Đang tải cấu hình…"
            : saving
              ? "Đang lưu và xác minh cấu hình…"
              : hasChanges
                ? "Bạn có thay đổi chưa được lưu."
                : "Cấu hình đã được lưu."}
        </p>
        <button
          type="button"
          onClick={saveSettings}
          disabled={loading || saving || !hasChanges}
          className="min-w-44 py-3 px-5 rounded-xl font-semibold text-sm transition bg-cyan-500 text-[#0f1629] hover:bg-cyan-400 disabled:cursor-not-allowed disabled:opacity-50"
        >
          {saving ? "Đang lưu…" : hasChanges ? "Lưu cấu hình" : "Đã lưu"}
        </button>
      </div>
    </div>
  );
}
