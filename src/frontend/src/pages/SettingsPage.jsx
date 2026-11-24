import { useEffect, useMemo, useRef, useState } from "react";
import { useRealtimeInvalidation } from "../hooks/useRealtimeInvalidation";
import { ApiError, isMockApiEnabled } from "../api/client";
import { settingsService } from "../services/settingsService";
import {
  DEFAULT_LOCAL_PREFERENCES,
  getLocalPreferences,
  updateLocalPreferences,
} from "../services/localPreferencesService";

const SETTING_FIELDS = [
  "automation_mode",
  "temperature_threshold",
  "away_mode",
  "confirm_override_enabled",
  "max_sensor_age_seconds",
  "suggestion_ttl_seconds",
];
const NUMBER_FIELDS = new Set([
  "temperature_threshold",
  "max_sensor_age_seconds",
  "suggestion_ttl_seconds",
]);

const notificationOptions = [
  {
    key: "temperatureAlerts",
    label: "Cảnh báo nhiệt độ",
    description: "Tùy chọn hiển thị thông báo nhiệt độ trên giao diện.",
  },
  {
    key: "securityEvents",
    label: "Sự kiện an ninh",
    description: "Tùy chọn hiển thị thông báo sự kiện an ninh trên giao diện.",
  },
  {
    key: "deviceOffline",
    label: "Thiết bị ngoại tuyến",
    description: "Tùy chọn hiển thị thông báo khi Gateway/thiết bị mất kết nối.",
  },
  {
    key: "aiRecommendations",
    label: "Đề xuất từ Mi-chan",
    description: "Tùy chọn hiển thị thông báo về đề xuất trên giao diện.",
  },
];

const cardClass = "rounded-2xl bg-[#162040] border border-white/5 p-5 space-y-4";
const headingClass = "text-sm font-semibold text-white";
const inputClass =
  "w-full rounded-xl border border-white/10 bg-[#0f1629] px-3 py-2.5 text-sm text-slate-100 outline-none focus:border-cyan-500/60 disabled:cursor-not-allowed disabled:opacity-55";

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

function formatDate(value) {
  if (!value) return "—";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "—";
  return new Intl.DateTimeFormat("vi-VN", {
    dateStyle: "medium",
    timeStyle: "short",
  }).format(date);
}

function draftValue(key, value) {
  return NUMBER_FIELDS.has(key) ? String(value ?? "") : value;
}

function buildPatch(saved, draft) {
  const patch = { expected_version: saved.settings_version };

  for (const key of SETTING_FIELDS) {
    let nextValue = draft[key];
    if (NUMBER_FIELDS.has(key)) {
      if (String(nextValue).trim() === "") {
        throw new TypeError("Vui lòng nhập đầy đủ các giá trị số.");
      }
      nextValue = Number(nextValue);
      if (!Number.isFinite(nextValue)) {
        throw new TypeError("Giá trị cấu hình phải là số hợp lệ.");
      }
    }

    if (nextValue !== saved[key]) patch[key] = nextValue;
  }

  if ("temperature_threshold" in patch) {
    const value = patch.temperature_threshold;
    if (
      value < 0 ||
      value > 50 ||
      Math.abs(value * 10 - Math.round(value * 10)) >= 1e-8
    ) {
      throw new TypeError("Ngưỡng nhiệt độ phải từ 0 đến 50°C, bước 0,1°C.");
    }
  }
  for (const key of ["max_sensor_age_seconds", "suggestion_ttl_seconds"]) {
    if (key in patch && (!Number.isInteger(patch[key]) || patch[key] < 1 || patch[key] > 3600)) {
      throw new TypeError("Thời hạn phải là số nguyên từ 1 đến 3600 giây.");
    }
  }
  if (patch.automation_mode && !["Suggest", "Auto"].includes(patch.automation_mode)) {
    throw new TypeError("Chế độ tự động không hợp lệ.");
  }
  if ("away_mode" in patch && typeof patch.away_mode !== "boolean") {
    throw new TypeError("Away Mode phải là giá trị bật/tắt.");
  }
  if (
    "confirm_override_enabled" in patch &&
    typeof patch.confirm_override_enabled !== "boolean"
  ) {
    throw new TypeError("Confirm Override phải là giá trị bật/tắt.");
  }
  if (Object.keys(patch).length === 1) return null;
  return patch;
}

function toDraft(settings) {
  return Object.fromEntries(
    SETTING_FIELDS.map((key) => [key, draftValue(key, settings[key])]),
  );
}

function describeSaveError(error) {
  if (error?.status === 409 || error?.code === "SETTINGS_VERSION_CONFLICT") {
    return "Cấu hình đã được cập nhật từ một phiên khác. Hãy tải lại bản mới nhất, kiểm tra thay đổi rồi mới lưu tiếp. Frontend không tự ghi đè hoặc gửi lại PATCH cũ.";
  }
  if (error?.status === 403) {
    return "Tài khoản hiện tại không có quyền ADMIN để thay đổi cấu hình Backend.";
  }
  if (error?.status === 422) {
    return "Backend từ chối một hoặc nhiều giá trị cấu hình. Kiểm tra lại miền giá trị và độ chính xác của các trường.";
  }
  if (error?.status === 503) {
    return "Backend chưa thể đọc hoặc cập nhật System Settings. Dữ liệu hiện tại không bị Frontend tự sửa.";
  }
  if (error instanceof ApiError) return error.message;
  return error?.message || "Không thể lưu cấu hình hệ thống.";
}

export default function SettingsPage({ currentUser }) {
  const [savedSettings, setSavedSettings] = useState(null);
  const [draft, setDraft] = useState(null);
  const [localPreferences, setLocalPreferences] = useState(() => getLocalPreferences());
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [loadError, setLoadError] = useState("");
  const [saveError, setSaveError] = useState("");
  const [notice, setNotice] = useState("");
  const [reloadKey, setReloadKey] = useState(0);
  const [hasVersionConflict, setHasVersionConflict] = useState(false);
  const [externalSettingsChanged, setExternalSettingsChanged] = useState(false);
  const hasChangesRef = useRef(false);
  const savingRef = useRef(false);

  const isAdmin = isMockApiEnabled || String(currentUser?.role || "").toUpperCase() === "ADMIN";
  const hasChanges = useMemo(() => {
    if (!savedSettings || !draft) return false;
    try {
      return Boolean(buildPatch(savedSettings, draft));
    } catch {
      return true;
    }
  }, [savedSettings, draft]);

  useEffect(() => {
    hasChangesRef.current = hasChanges;
  }, [hasChanges]);

  useRealtimeInvalidation(["settings.updated"], () => {
    if (hasChangesRef.current || savingRef.current) {
      setExternalSettingsChanged(true);
      return;
    }
    setLoading(true);
    setLoadError("");
    setReloadKey((value) => value + 1);
  });

  useEffect(() => {
    let isActive = true;

    settingsService
      .get()
      .then((settings) => {
        if (!isActive) return;
        setSavedSettings(settings);
        setDraft(toDraft(settings));
        setHasVersionConflict(false);
      })
      .catch((error) => {
        if (!isActive) return;
        setLoadError(error?.message || "Không thể tải cấu hình Backend.");
      })
      .finally(() => {
        if (isActive) setLoading(false);
      });

    return () => {
      isActive = false;
    };
  }, [reloadKey]);

  function updateDraft(key, value) {
    setDraft((current) => ({ ...current, [key]: value }));
    setSaveError("");
    setNotice("");
    setHasVersionConflict(false);
  }

  async function saveSettings() {
    if (!savedSettings || !draft || !isAdmin || saving || loading || hasVersionConflict) return;

    let patch;
    try {
      patch = buildPatch(savedSettings, draft);
    } catch (error) {
      setSaveError(error.message);
      return;
    }
    if (!patch) return;

    savingRef.current = true;
    setSaving(true);
    setSaveError("");
    setNotice("");
    try {
      const updated = await settingsService.patch(patch);
      setSavedSettings(updated);
      setDraft(toDraft(updated));
      setHasVersionConflict(false);
      setExternalSettingsChanged(false);
      setNotice(
        updated.gateway_sync.status === "PENDING"
          ? "Cấu hình đã được lưu trong Backend. Một số cấu hình đang chờ Gateway xác nhận phiên bản mới."
          : "Cấu hình đã được lưu thành công trong Backend.",
      );
    } catch (error) {
      setSaveError(describeSaveError(error));
      if (error?.status === 409 || error?.code === "SETTINGS_VERSION_CONFLICT") {
        setHasVersionConflict(true);
      }
    } finally {
      savingRef.current = false;
      setSaving(false);
    }
  }

  function reloadSettings() {
    setLoading(true);
    setLoadError("");
    setSaveError("");
    setNotice("");
    setExternalSettingsChanged(false);
    setReloadKey((value) => value + 1);
  }

  function updateLocalVoice(key, value) {
    setLocalPreferences(
      updateLocalPreferences({ voice: { [key]: value } }),
    );
  }

  function updateLocalNotification(key, value) {
    setLocalPreferences(
      updateLocalPreferences({ notifications: { [key]: value } }),
    );
  }

  const backendCardClass = `${cardClass} ${loading ? "opacity-80" : ""}`;
  const backendControlsDisabled = loading || saving || !isAdmin || !savedSettings || hasVersionConflict;
  const sync = savedSettings?.gateway_sync;

  return (
    <div className="mx-auto max-w-4xl space-y-5 p-6">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 className="text-base font-semibold text-white">Cài đặt hệ thống</h2>
          <p className="mt-1 text-xs leading-5 text-slate-400">
            Cấu hình Backend của ngôi nhà được quản lý riêng với tùy chọn cá nhân trên trình duyệt.
          </p>
        </div>
        {isMockApiEnabled ? (
          <span className="rounded-full border border-amber-400/30 bg-amber-400/10 px-3 py-1 text-[10px] font-semibold text-amber-200">
            DỮ LIỆU MÔ PHỎNG
          </span>
        ) : (
          <span className="rounded-full border border-cyan-400/20 bg-cyan-400/10 px-3 py-1 text-[10px] font-semibold text-cyan-200">
            BACKEND API v1.0.0
          </span>
        )}
      </div>

      {externalSettingsChanged && (
        <div role="status" className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-amber-400/30 bg-amber-400/10 px-4 py-3">
          <p className="text-sm leading-5 text-amber-100">
            Cấu hình Backend đã thay đổi ở một phiên khác. Bản nháp hiện tại được giữ nguyên; hãy tải cấu hình mới và xem lại trước khi lưu.
          </p>
          <button type="button" onClick={reloadSettings} disabled={loading || saving} className="shrink-0 text-xs text-amber-100 underline disabled:opacity-50">
            Tải cấu hình mới
          </button>
        </div>
      )}
      {loadError && (
        <div role="alert" className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-red-500/30 bg-red-500/10 px-4 py-3">
          <p className="text-sm text-red-200">{loadError}</p>
          <button type="button" onClick={reloadSettings} disabled={loading} className="text-xs text-red-100 underline disabled:opacity-50">
            Tải lại
          </button>
        </div>
      )}
      {saveError && (
        <div role="alert" className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-red-500/30 bg-red-500/10 px-4 py-3">
          <p className="text-sm leading-5 text-red-200">{saveError}</p>
          {hasVersionConflict && (
            <button type="button" onClick={reloadSettings} disabled={loading || saving} className="shrink-0 text-xs text-red-100 underline disabled:opacity-50">
              Tải cấu hình mới
            </button>
          )}
        </div>
      )}
      {notice && (
        <div role="status" className="rounded-xl border border-green-500/30 bg-green-500/10 px-4 py-3 text-sm leading-5 text-green-200">
          ✓ {notice}
        </div>
      )}

      {!isAdmin && !isMockApiEnabled && (
        <div className="rounded-xl border border-amber-400/20 bg-amber-400/10 px-4 py-3 text-xs leading-5 text-amber-100">
          Tài khoản {currentUser?.role || "HOME_USER"} có thể xem cấu hình hệ thống nhưng chỉ ADMIN được phép cập nhật sáu trường Backend. Tùy chọn cá nhân phía dưới vẫn có thể thay đổi trên trình duyệt này.
        </div>
      )}

      <section className={backendCardClass} aria-busy={loading || saving}>
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <h3 className={headingClass}>Cấu hình Backend</h3>
            <p className="mt-1 text-xs leading-5 text-slate-400">
              Sáu trường dưới đây được lưu trong database của Backend. PATCH sử dụng settings_version để tránh ghi đè thay đổi của phiên khác.
            </p>
          </div>
          {savedSettings && (
            <span className="rounded-lg border border-white/10 bg-[#0f1629] px-2.5 py-1 text-[10px] text-slate-300">
              Version {savedSettings.settings_version}
            </span>
          )}
        </div>

        {loading && <p className="text-sm text-slate-400">Đang tải cấu hình từ Backend…</p>}

        {savedSettings && draft && (
          <>
            <div className="grid gap-4 md:grid-cols-2">
              <div className="space-y-2 rounded-xl border border-white/5 bg-[#0f1629]/70 p-4">
                <div>
                  <p className="text-sm font-medium text-slate-100">Chế độ hiện diện</p>
                  <p className="mt-1 text-[11px] leading-4 text-slate-500">Home/Away độc lập với chế độ tự động Suggest/Auto.</p>
                </div>
                <div className="grid grid-cols-2 gap-2">
                  {[{ value: false, label: "🏠 Home" }, { value: true, label: "🚪 Away" }].map((item) => (
                    <button
                      key={String(item.value)}
                      type="button"
                      disabled={backendControlsDisabled}
                      aria-pressed={draft.away_mode === item.value}
                      onClick={() => updateDraft("away_mode", item.value)}
                      className={`rounded-lg border px-3 py-2.5 text-sm font-medium transition disabled:cursor-not-allowed disabled:opacity-50 ${draft.away_mode === item.value ? "border-cyan-500/50 bg-cyan-500/15 text-cyan-300" : "border-white/10 text-slate-400 hover:border-white/20"}`}
                    >
                      {item.label}
                    </button>
                  ))}
                </div>
              </div>

              <label className="space-y-2 rounded-xl border border-white/5 bg-[#0f1629]/70 p-4">
                <span className="block text-sm font-medium text-slate-100">Chế độ tự động hóa</span>
                <span className="block text-[11px] leading-4 text-slate-500">Suggest: Backend đưa ra đề xuất. Auto: Backend xét chính sách tự động khi xử lý telemetry.</span>
                <select className={inputClass} value={draft.automation_mode} disabled={backendControlsDisabled} onChange={(event) => updateDraft("automation_mode", event.target.value)}>
                  <option value="Suggest">Suggest</option>
                  <option value="Auto">Auto</option>
                </select>
              </label>

              <label className="space-y-2 rounded-xl border border-white/5 bg-[#0f1629]/70 p-4">
                <span className="block text-sm font-medium text-slate-100">Ngưỡng nhiệt độ</span>
                <span className="block text-[11px] leading-4 text-slate-500">Đơn vị °C, từ 0 đến 50, độ chính xác 0,1°C.</span>
                <div className="flex items-center gap-2">
                  <input className={inputClass} type="number" inputMode="decimal" min="0" max="50" step="0.1" value={draft.temperature_threshold} disabled={backendControlsDisabled} onChange={(event) => updateDraft("temperature_threshold", event.target.value)} />
                  <span className="text-sm font-semibold text-cyan-300">°C</span>
                </div>
              </label>

              <div className="flex items-center justify-between gap-4 rounded-xl border border-white/5 bg-[#0f1629]/70 p-4">
                <div>
                  <p className="text-sm font-medium text-slate-100">Cho phép xác nhận ghi đè</p>
                  <p className="mt-1 text-[11px] leading-4 text-slate-500">Backend dùng tùy chọn này khi người dùng xác nhận một suggestion.</p>
                </div>
                <Toggle checked={draft.confirm_override_enabled} onChange={(value) => updateDraft("confirm_override_enabled", value)} label="Cho phép xác nhận ghi đè" disabled={backendControlsDisabled} />
              </div>

              <label className="space-y-2 rounded-xl border border-white/5 bg-[#0f1629]/70 p-4">
                <span className="block text-sm font-medium text-slate-100">Tuổi dữ liệu cảm biến tối đa</span>
                <span className="block text-[11px] leading-4 text-slate-500">Giây; từ 1 đến 3600. Dùng khi đánh giá freshness.</span>
                <input className={inputClass} type="number" inputMode="numeric" min="1" max="3600" step="1" value={draft.max_sensor_age_seconds} disabled={backendControlsDisabled} onChange={(event) => updateDraft("max_sensor_age_seconds", event.target.value)} />
              </label>

              <label className="space-y-2 rounded-xl border border-white/5 bg-[#0f1629]/70 p-4">
                <span className="block text-sm font-medium text-slate-100">Thời hạn suggestion</span>
                <span className="block text-[11px] leading-4 text-slate-500">Giây; từ 1 đến 3600. Áp dụng cho suggestion mới.</span>
                <input className={inputClass} type="number" inputMode="numeric" min="1" max="3600" step="1" value={draft.suggestion_ttl_seconds} disabled={backendControlsDisabled} onChange={(event) => updateDraft("suggestion_ttl_seconds", event.target.value)} />
              </label>
            </div>

            <div className="rounded-xl border border-white/5 bg-[#0f1629]/70 p-4">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div>
                  <p className="text-sm font-medium text-slate-100">Đồng bộ cấu hình với Gateway</p>
                  <p className="mt-1 text-[11px] text-slate-500">Gateway ID: {sync?.gateway_id || "—"}</p>
                </div>
                <span className={`rounded-full border px-3 py-1 text-[10px] font-semibold ${sync?.status === "SYNCED" ? "border-green-500/30 bg-green-500/10 text-green-300" : "border-amber-500/30 bg-amber-500/10 text-amber-200"}`}>
                  {sync?.status || "UNKNOWN"}
                </span>
              </div>
              <div className="mt-3 grid gap-2 text-[11px] text-slate-400 sm:grid-cols-3">
                <p>Phiên bản mong muốn: <strong className="text-slate-200">{sync?.desired_gateway_version ?? "—"}</strong></p>
                <p>Gateway đã xác nhận: <strong className="text-slate-200">{sync?.acknowledged_gateway_version ?? "Chưa có"}</strong></p>
                <p>ACK gần nhất: <strong className="text-slate-200">{formatDate(sync?.last_ack_at)}</strong></p>
              </div>
              <p className="mt-3 text-[11px] leading-5 text-slate-500">
                SYNCED chỉ xác nhận Gateway đã gửi receipt cho phiên bản cấu hình tương ứng; không chứng minh Gateway đang ONLINE hoặc thiết bị vật lý đã thực thi lệnh.
              </p>
            </div>

            <div className="flex flex-wrap items-center justify-between gap-3 border-t border-white/5 pt-4">
              <div className="text-[11px] leading-5 text-slate-500">
                <p>Backend cập nhật: {formatDate(savedSettings.updated_at)}</p>
                <p>{hasChanges ? "Có thay đổi chưa lưu." : "Không có thay đổi chưa lưu."}</p>
              </div>
              <div className="flex flex-wrap gap-2">
                <button type="button" onClick={reloadSettings} disabled={loading || saving} className="rounded-xl border border-white/10 px-4 py-2.5 text-xs font-medium text-slate-300 hover:bg-white/5 disabled:opacity-50">
                  Tải lại cấu hình
                </button>
                {isAdmin && (
                  <button type="button" onClick={saveSettings} disabled={backendControlsDisabled || !hasChanges} className="rounded-xl bg-cyan-500 px-5 py-2.5 text-xs font-semibold text-[#0f1629] transition hover:bg-cyan-400 disabled:cursor-not-allowed disabled:opacity-50">
                    {saving ? "Đang lưu…" : "Lưu cấu hình Backend"}
                  </button>
                )}
              </div>
            </div>
          </>
        )}
      </section>

      <section className={cardClass}>
        <div>
          <h3 className={headingClass}>Tùy chọn cá nhân trên trình duyệt</h3>
          <p className="mt-1 text-xs leading-5 text-slate-400">
            Các mục này được lưu trên trình duyệt hiện tại, không gửi lên Backend và không thay đổi quy tắc phát hiện, cảnh báo hoặc điều khiển của hệ thống.
          </p>
        </div>

        <div className="flex flex-wrap items-center justify-between gap-4 border-t border-white/5 pt-3">
          <div>
            <p className="text-sm font-medium text-slate-100">Ngôn ngữ Voice Assistant</p>
            <p className="mt-1 text-[11px] text-slate-500">Ngôn ngữ browser Speech Recognition và Text-to-Speech.</p>
          </div>
          <select className="min-w-36 rounded-lg border border-white/10 bg-[#0f1629] px-3 py-2 text-xs text-slate-100" value={localPreferences.voice.language} onChange={(event) => updateLocalVoice("language", event.target.value)}>
            <option value="vi-VN">Tiếng Việt</option>
            <option value="en-US">English (US)</option>
          </select>
        </div>

        <div className="flex items-center justify-between gap-4 border-t border-white/5 pt-3">
          <div>
            <p className="text-sm font-medium text-slate-100">Phản hồi bằng giọng nói (TTS)</p>
            <p className="mt-1 text-[11px] text-slate-500">Bật/tắt việc trình duyệt đọc phản hồi Voice Assistant.</p>
          </div>
          <Toggle checked={localPreferences.voice.ttsEnabled} onChange={(value) => updateLocalVoice("ttsEnabled", value)} label="Bật phản hồi bằng giọng nói" />
        </div>

        <div className="space-y-3 border-t border-white/5 pt-3">
          <div>
            <p className="text-sm font-medium text-slate-100">Tùy chọn thông báo giao diện</p>
            <p className="mt-1 text-[11px] leading-4 text-slate-500">Đây là tùy chọn cục bộ. Ở Phase 5.1, các cờ này được lưu cục bộ; việc áp dụng chúng vào giao diện Alerts sẽ được nối ở Phase 5.2. Chúng không tắt alert, alarm hoặc security rule ở Backend.</p>
          </div>
          {notificationOptions.map((option) => (
            <div key={option.key} className="flex items-center justify-between gap-4 border-t border-white/5 pt-3 first:border-0 first:pt-0">
              <div>
                <p className="text-sm text-slate-200">{option.label}</p>
                <p className="mt-1 text-[10px] text-slate-500">{option.description}</p>
              </div>
              <Toggle checked={Boolean(localPreferences.notifications[option.key])} onChange={(value) => updateLocalNotification(option.key, value)} label={option.label} />
            </div>
          ))}
        </div>
        <p className="text-[10px] text-slate-500" role="status">
          Tùy chọn cá nhân được lưu tự động trên trình duyệt này. Mặc định: TTS {DEFAULT_LOCAL_PREFERENCES.voice.ttsEnabled ? "bật" : "tắt"}.
        </p>
      </section>
    </div>
  );
}
