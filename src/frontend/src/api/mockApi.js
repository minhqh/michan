import { cmdHistory, envHistory, sensorHistory } from "../data/mockData";

// This module simulates the proposed Backend contract. It is intentionally isolated
// so services can switch to HTTP requests without changing React pages.
const delay = (ms = 250) => new Promise((resolve) => setTimeout(resolve, ms));
const now = () => new Date().toISOString();

let sensors = {
  temperature: 33,
  humidity: 75,
  light: 420,
  sensorStatus: "online",
  updatedAt: now(),
};

let devices = [
  {
    deviceId: "fan",
    name: "Mini Fan",
    type: "fan",
    status: "on",
    online: true,
    source: "voice",
    lastUpdated: now(),
  },
  {
    deviceId: "door",
    name: "Smart Door",
    type: "door",
    status: "closed",
    online: true,
    source: "manual",
    lastUpdated: now(),
  },
  {
    deviceId: "warning_led",
    name: "Warning LED",
    type: "warning_led",
    status: "off",
    online: true,
    source: "auto",
    lastUpdated: now(),
  },
];

let commands = [...cmdHistory].map((command, index) => ({
  id: command.id || `seed-command-${index + 1}`,
  ...command,
}));

let settings = {
  operationMode: "home",
  temperatureThreshold: 32,
  voice: {
    language: "vi-VN",
    ttsEnabled: true,
  },
  notifications: {
    temperatureAlerts: true,
    securityEvents: true,
    deviceOffline: true,
    aiRecommendations: true,
  },
};

const cloneSettings = (value) => ({
  ...value,
  voice: { ...value.voice },
  notifications: { ...value.notifications },
});

const getDeviceLabel = (deviceId) =>
  ({
    fan: "Fan",
    door: "Door",
    warning_led: "LED",
    environment: "Environment",
  })[deviceId] ||
  deviceId ||
  "System";

const inferIntent = (deviceId, action) => {
  const intents = {
    fan: { turn_on: "TURN_ON_FAN", turn_off: "TURN_OFF_FAN" },
    door: { open: "OPEN_DOOR", close: "CLOSE_DOOR" },
    warning_led: { turn_on: "TURN_ON_LED", turn_off: "TURN_OFF_LED" },
  };
  return intents[deviceId]?.[action] || "UNKNOWN";
};

function appendCommandLog({
  rawText = "—",
  intent = "UNKNOWN",
  confidence = 1,
  deviceId = null,
  source = "manual",
  status = "success",
  message = "",
}) {
  const device = devices.find((item) => item.deviceId === deviceId);
  commands.unshift({
    id: `command-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`,
    timestamp: now(),
    ts: now(),
    rawText,
    voice: rawText,
    intent,
    confidence,
    conf: Math.round(confidence * 100),
    deviceId,
    device: device?.name || getDeviceLabel(deviceId),
    source:
      source === "voice"
        ? "Voice"
        : source === "alert"
          ? "Alert"
          : source === "auto"
            ? "Auto"
            : "Manual",
    status,
    message,
  });
}

function normalizeCommand(command) {
  const deviceName = command.device || getDeviceLabel(command.deviceId);
  const source = String(command.source || "manual").toLowerCase();
  const rawStatus = String(command.status || "pending").toLowerCase();
  const status =
    rawStatus === "success" || rawStatus === "executed"
      ? "success"
      : rawStatus === "failed" || rawStatus === "error"
        ? "failed"
        : rawStatus === "unknown"
          ? "unknown"
          : "pending";
  const rawConfidence = command.confidence ?? command.conf;
  const confidence =
    rawConfidence == null
      ? null
      : Number(rawConfidence) > 1
        ? Number(rawConfidence) / 100
        : Number(rawConfidence);

  return {
    id: command.id,
    timestamp: command.timestamp || command.ts || now(),
    rawText: command.rawText || command.voice || "—",
    intent: command.intent || "UNKNOWN",
    confidence: Number.isFinite(confidence) ? confidence : null,
    deviceId:
      command.deviceId ||
      { Fan: "fan", Door: "door", LED: "warning_led" }[deviceName] ||
      null,
    device: deviceName,
    source:
      source === "voice"
        ? "Voice"
        : source === "alert"
          ? "Alert"
          : source === "auto"
            ? "Auto"
            : "Manual",
    status,
    message: command.message || "",
  };
}

// Seed alerts for the Frontend prototype. The Backend should return the same
// shape (id, type, title, message, device, severity, createdAt, status,
// recommendation) when the real API is integrated.
const minutesAgo = (minutes) =>
  new Date(Date.now() - minutes * 60_000).toISOString();
let alerts = [
  {
    id: "alert-temp-high",
    type: "warning",
    title: "Nhiệt độ cao",
    message:
      "Nhiệt độ phòng đang khá cao (33°C). Bạn có muốn bật quạt để làm mát không?",
    device: "DHT11 Sensor",
    severity: "Warning",
    createdAt: minutesAgo(5),
    status: "active",
    recommendation: { label: "Bật quạt", deviceId: "fan", action: "turn_on" },
  },
  {
    id: "alert-door-open",
    type: "critical",
    title: "Cảnh báo an ninh",
    message:
      "Phát hiện cửa mở khi hệ thống đang ở chế độ Away. Vui lòng kiểm tra ngay.",
    device: "Smart Door",
    severity: "Critical",
    createdAt: minutesAgo(35),
    status: "active",
    recommendation: null,
  },
  {
    id: "alert-sensor-offline",
    type: "error",
    title: "Sensor Disconnected",
    message:
      "DHT11 Sensor không phản hồi. Hãy kiểm tra nguồn điện và kết nối phần cứng.",
    device: "DHT11",
    severity: "Error",
    createdAt: minutesAgo(90),
    status: "active",
    recommendation: null,
  },
];

export const mockApi = {
  async getCurrentSensors() {
    await delay();
    return { success: true, data: { ...sensors } };
  },

  async getSensorHistory() {
    await delay();
    return { success: true, data: envHistory.map((item) => ({ ...item })) };
  },

  async getDevices() {
    await delay();
    return { success: true, data: devices.map((device) => ({ ...device })) };
  },

  async getDevice(deviceId) {
    await delay();
    const device = devices.find((item) => item.deviceId === deviceId);
    if (!device)
      return {
        success: false,
        error: {
          code: "DEVICE_NOT_FOUND",
          message: "Không tìm thấy thiết bị.",
        },
      };
    return { success: true, data: { ...device } };
  },

  async sendDeviceCommand(deviceId, action, source = "manual", metadata = {}) {
    await delay(500);
    const device = devices.find((item) => item.deviceId === deviceId);
    const intent = metadata.intent || inferIntent(deviceId, action);
    const logDetails = {
      rawText: metadata.rawText || "—",
      intent,
      confidence: metadata.confidence ?? (source === "voice" ? 0.9 : 1),
      deviceId,
      source,
    };

    try {
      if (!device) throw new Error("Không tìm thấy thiết bị.");
      if (!device.online)
        throw new Error("Thiết bị đang ngoại tuyến. Không thể gửi lệnh.");

      const allowedActions = {
        fan: ["turn_on", "turn_off"],
        door: ["open", "close"],
        warning_led: ["turn_on", "turn_off"],
      };
      if (!allowedActions[deviceId]?.includes(action))
        throw new Error("Lệnh điều khiển không hợp lệ.");

      device.status = {
        turn_on: "on",
        turn_off: "off",
        open: "open",
        close: "closed",
      }[action];
      device.source = source;
      device.lastUpdated = now();
      appendCommandLog({
        ...logDetails,
        status: "success",
        message: `Đã mô phỏng thực thi lệnh ${action}.`,
      });
      return {
        success: true,
        data: {
          deviceId,
          status: device.status,
          commandStatus: "executed",
          message: `Đã mô phỏng thực thi lệnh ${action}.`,
          updatedAt: device.lastUpdated,
        },
      };
    } catch (error) {
      appendCommandLog({
        ...logDetails,
        status: "failed",
        message: error.message,
      });
      throw error;
    }
  },

  async processVoiceCommand(rawText) {
    await delay(450);
    const text = String(rawText || "")
      .trim()
      .toLocaleLowerCase("vi-VN");
    let intent = "UNKNOWN";
    let deviceId = null;
    let action = null;
    let confidence = 0.42;

    const includesAny = (...phrases) =>
      phrases.some((phrase) => text.includes(phrase));
    if (includesAny("bật quạt", "mở quạt", "cho quạt chạy", "quạt lên")) {
      intent = "TURN_ON_FAN";
      deviceId = "fan";
      action = "turn_on";
      confidence = 0.96;
    } else if (includesAny("tắt quạt", "ngừng quạt", "dừng quạt")) {
      intent = "TURN_OFF_FAN";
      deviceId = "fan";
      action = "turn_off";
      confidence = 0.96;
    } else if (includesAny("mở cửa", "mở cổng")) {
      intent = "OPEN_DOOR";
      deviceId = "door";
      action = "open";
      confidence = 0.94;
    } else if (includesAny("đóng cửa", "khép cửa")) {
      intent = "CLOSE_DOOR";
      deviceId = "door";
      action = "close";
      confidence = 0.94;
    } else if (
      includesAny("bật đèn cảnh báo", "bật đèn báo", "bật led cảnh báo")
    ) {
      intent = "TURN_ON_LED";
      deviceId = "warning_led";
      action = "turn_on";
      confidence = 0.94;
    } else if (
      includesAny("tắt đèn cảnh báo", "tắt đèn báo", "tắt led cảnh báo")
    ) {
      intent = "TURN_OFF_LED";
      deviceId = "warning_led";
      action = "turn_off";
      confidence = 0.94;
    } else if (
      includesAny(
        "nhiệt độ",
        "độ ẩm",
        "ánh sáng",
        "tình trạng phòng",
        "trạng thái môi trường",
      )
    ) {
      intent = "GET_ENV_STATUS";
      confidence = 0.91;
    }

    if (intent === "UNKNOWN" || confidence < 0.6) {
      appendCommandLog({
        rawText,
        intent,
        confidence,
        deviceId: null,
        source: "voice",
        status: "unknown",
        message: "Không đủ độ tin cậy để thực thi câu lệnh.",
      });
      return {
        success: true,
        data: {
          transcript: rawText,
          intent,
          confidence,
          executed: false,
          message:
            "Mình chưa hiểu rõ câu lệnh. Bạn hãy thử nói cụ thể hơn nhé.",
          deviceId: null,
        },
      };
    }

    if (intent === "GET_ENV_STATUS") {
      appendCommandLog({
        rawText,
        intent,
        confidence,
        deviceId: "environment",
        source: "voice",
        status: "success",
        message: "Đã truy vấn thông tin môi trường.",
      });
      return {
        success: true,
        data: {
          transcript: rawText,
          intent,
          confidence,
          executed: true,
          message: `Nhiệt độ hiện tại ${sensors.temperature} độ C, độ ẩm ${sensors.humidity} phần trăm và ánh sáng ${sensors.light}.`,
          deviceId: null,
          sensors: { ...sensors },
        },
      };
    }

    try {
      const result = await this.sendDeviceCommand(deviceId, action, "voice", {
        rawText,
        intent,
        confidence,
      });
      // const device = devices.find((item) => item.deviceId === deviceId);
      const verb =
        action === "turn_on"
          ? "bật"
          : action === "turn_off"
            ? "tắt"
            : action === "open"
              ? "mở"
              : "đóng";
      const deviceName =
        deviceId === "fan"
          ? "quạt"
          : deviceId === "door"
            ? "cửa"
            : "đèn cảnh báo";
      return {
        success: true,
        data: {
          transcript: rawText,
          intent,
          confidence,
          executed: result.data.commandStatus === "executed",
          message: `Dạ, Mi-chan đã ${verb} ${deviceName} cho bạn rồi ạ.`,
          deviceId,
          status: result.data.status,
        },
      };
    } catch (error) {
      return {
        success: true,
        data: {
          transcript: rawText,
          intent,
          confidence,
          executed: false,
          message: error.message,
          deviceId,
        },
      };
    }
  },

  async getAlerts(filters = {}) {
    await delay();
    const status = filters?.status || "all";
    const result = alerts
      .filter((alert) => status === "all" || alert.status === status)
      .sort((a, b) => new Date(b.createdAt) - new Date(a.createdAt))
      .map((alert) => ({
        ...alert,
        recommendation: alert.recommendation
          ? { ...alert.recommendation }
          : null,
      }));
    return { success: true, data: result };
  },

  async acknowledgeAlert(alertId) {
    await delay(200);
    const alert = alerts.find((item) => item.id === alertId);
    if (!alert) throw new Error("Không tìm thấy cảnh báo.");

    alert.status = "acknowledged";
    alert.acknowledgedAt = now();
    return { success: true, data: { ...alert } };
  },

  async getCommandHistory(filters = {}) {
    await delay();
    const normalized = commands.map(normalizeCommand);
    const filtered = normalized
      .filter((command) => {
        if (
          filters.source &&
          filters.source !== "all" &&
          command.source.toLowerCase() !== filters.source.toLowerCase()
        )
          return false;
        if (
          filters.intent &&
          filters.intent !== "all" &&
          command.intent !== filters.intent
        )
          return false;
        if (
          filters.device &&
          filters.device !== "all" &&
          command.deviceId !== filters.device
        )
          return false;
        if (
          filters.status &&
          filters.status !== "all" &&
          command.status !== filters.status
        )
          return false;

        if (filters.range && filters.range !== "all") {
          const days =
            filters.range === "today" ? 1 : filters.range === "7d" ? 7 : 30;
          const timestamp = new Date(command.timestamp).getTime();
          if (
            !Number.isFinite(timestamp) ||
            Date.now() - timestamp > days * 24 * 60 * 60 * 1000
          )
            return false;
        }

        if (filters.search) {
          const query = String(filters.search)
            .trim()
            .toLocaleLowerCase("vi-VN");
          const haystack =
            `${command.rawText} ${command.intent} ${command.device} ${command.source} ${command.message}`.toLocaleLowerCase(
              "vi-VN",
            );
          if (!haystack.includes(query)) return false;
        }
        return true;
      })
      .sort((a, b) => new Date(b.timestamp) - new Date(a.timestamp));

    return { success: true, data: filtered };
  },

  async getSettings() {
    await delay();
    return { success: true, data: cloneSettings(settings) };
  },

  async updateSettings(payload = {}) {
    await delay(350);
    const nextThreshold = Number(
      payload.temperatureThreshold ?? settings.temperatureThreshold,
    );
    if (
      !Number.isFinite(nextThreshold) ||
      nextThreshold < 20 ||
      nextThreshold > 40
    ) {
      throw new Error("Ngưỡng nhiệt độ phải nằm trong khoảng 20–40°C.");
    }
    const nextMode = payload.operationMode ?? settings.operationMode;
    if (!["home", "away"].includes(nextMode))
      throw new Error("Chế độ hoạt động không hợp lệ.");

    settings = {
      ...settings,
      ...payload,
      operationMode: nextMode,
      temperatureThreshold: nextThreshold,
      voice: { ...settings.voice, ...(payload.voice || {}) },
      notifications: {
        ...settings.notifications,
        ...(payload.notifications || {}),
      },
    };
    return { success: true, data: cloneSettings(settings) };
  },

  async getSensorLogHistory() {
    await delay();
    return { success: true, data: sensorHistory.map((item) => ({ ...item })) };
  },
};
