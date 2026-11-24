import { useEffect, useRef, useState } from "react";
import { MicIconLg, SpeakerIcon } from "../components/icons/Icons";
import { voiceService, canRetryVoiceRequest, getVoiceErrorMessage } from "../services/voiceService";
import { commandService, createClientRequestId } from "../services/commandService";
import { useRealtimeInvalidation } from "../hooks/useRealtimeInvalidation";
import {
  getLocalPreferences,
  LOCAL_PREFERENCES_UPDATED_EVENT,
} from "../services/localPreferencesService";

const stateMeta = {
  ready: {
    label: "Sẵn sàng",
    color: "text-cyan-400",
    badge: "border-cyan-500/30 bg-cyan-500/10",
  },
  listening: {
    label: "Đang nghe…",
    color: "text-blue-400",
    badge: "border-blue-500/30 bg-blue-500/10",
  },
  processing: {
    label: "Đang xử lý…",
    color: "text-yellow-400",
    badge: "border-yellow-500/30 bg-yellow-500/10",
  },
  waiting: {
    label: "Đang chờ xác nhận",
    color: "text-amber-300",
    badge: "border-amber-500/30 bg-amber-500/10",
  },
  completed: {
    label: "Hoàn tất",
    color: "text-green-400",
    badge: "border-green-500/30 bg-green-500/10",
  },
  error: {
    label: "Có lỗi",
    color: "text-red-400",
    badge: "border-red-500/30 bg-red-500/10",
  },
};

const COMMAND_POLL_INTERVAL_MS = 2500;
const COMMAND_POLL_ATTEMPTS = 12;
const UNRESOLVED_STATUSES = new Set(["PENDING", "UNKNOWN"]);

const intentLabels = {
  TURN_ON_FAN: "Bật quạt",
  TURN_OFF_FAN: "Tắt quạt",
  TURN_ON_LIGHT: "Bật đèn",
  TURN_OFF_LIGHT: "Tắt đèn",
  OPEN_DOOR: "Mở cửa",
  CLOSE_DOOR: "Đóng cửa",
};

const intentLabelsEn = {
  TURN_ON_FAN: "turn on the fan",
  TURN_OFF_FAN: "turn off the fan",
  TURN_ON_LIGHT: "turn on the light",
  TURN_OFF_LIGHT: "turn off the light",
  OPEN_DOOR: "open the door",
  CLOSE_DOOR: "close the door",
};

const commandStatusMeta = {
  PENDING: { label: "Đã tiếp nhận · Đang xử lý", style: "text-cyan-200 bg-cyan-500/10 border-cyan-500/20" },
  SUCCEEDED: { label: "Thiết bị đã xác nhận thực thi", style: "text-green-200 bg-green-500/10 border-green-500/20" },
  FAILED: { label: "Thiết bị thực thi thất bại", style: "text-red-200 bg-red-500/10 border-red-500/20" },
  REJECTED: { label: "Backend từ chối lệnh", style: "text-red-200 bg-red-500/10 border-red-500/20" },
  UNKNOWN: { label: "Chưa xác định được kết quả", style: "text-amber-200 bg-amber-500/10 border-amber-500/20" },
};

const errorCodeLabels = {
  GATEWAY_OFFLINE: "Gateway offline",
  GATEWAY_UNAVAILABLE: "Gateway chưa sẵn sàng",
  DEVICE_BUSY: "Thiết bị đang bận",
  DEVICE_RESULT_UNRESOLVED: "Kết quả lệnh trước chưa xác định",
  PRIORITY_BLOCKED: "Bị chặn bởi chính sách ưu tiên",
  COMMAND_NOT_DISPATCHED: "Chưa chuyển được lệnh đến Gateway",
  DEVICE_FAILURE: "Thiết bị báo lỗi khi thực thi",
  COMMAND_EXPIRED: "Lệnh đã hết hạn",
  STORAGE_FULL: "Backend hết dung lượng lưu trữ",
  CLOCK_UNTRUSTED: "Đồng hồ Gateway chưa được xác thực",
  ACK_TIMEOUT: "Hết thời gian chờ xác nhận",
  GATEWAY_DISCONNECTED: "Gateway bị ngắt kết nối",
  BACKEND_RESTART: "Backend đã khởi động lại trong khi xử lý",
  TRANSPORT_UNCERTAIN: "Kênh truyền lệnh chưa xác định được kết quả",
};

const metricDefinitions = {
  DHT11: [
    { key: "temperature", label: "Nhiệt độ", labelEn: "Temperature" },
    { key: "humidity", label: "Độ ẩm", labelEn: "Humidity" },
  ],
  LDR: [{ key: "light", label: "Ánh sáng (raw)", labelEn: "Light (raw)" }],
  REED: [{ key: "door_open", label: "Trạng thái cửa", labelEn: "Door state" }],
};

function getSpeechRecognition() {
  if (typeof window === "undefined") return null;
  return window.SpeechRecognition || window.webkitSpeechRecognition || null;
}

function waitFor(ms, signal) {
  return new Promise((resolve) => {
    if (signal?.aborted) {
      resolve(false);
      return;
    }
    const timer = window.setTimeout(() => {
      signal?.removeEventListener("abort", onAbort);
      resolve(true);
    }, ms);
    const onAbort = () => {
      window.clearTimeout(timer);
      signal?.removeEventListener("abort", onAbort);
      resolve(false);
    };
    signal?.addEventListener("abort", onAbort, { once: true });
  });
}

function isUsableQuantity(quantity) {
  return (
    quantity &&
    quantity.quality === "VALID" &&
    quantity.freshness === "FRESH" &&
    typeof quantity.value === "number" &&
    Number.isFinite(quantity.value)
  );
}

function quantityDisplay(quantity, key, language) {
  if (!isUsableQuantity(quantity)) {
    if (quantity?.freshness === "STALE") return language === "en-US" ? "Stale data" : "Dữ liệu đã cũ";
    if (quantity?.freshness === "NO_DATA" || quantity?.quality === "MISSING") return language === "en-US" ? "No data" : "Chưa có dữ liệu";
    if (quantity?.quality === "INVALID") return language === "en-US" ? "Invalid data" : "Dữ liệu không hợp lệ";
    return language === "en-US" ? "Unavailable" : "Không khả dụng";
  }
  if (key === "door_open") {
    if (quantity.value === 1) return language === "en-US" ? "Open" : "Đang mở";
    if (quantity.value === 0) return language === "en-US" ? "Closed" : "Đang đóng";
  }
  const formatted = Number(quantity.value.toFixed(2)).toString();
  const unit = quantity.unit === "Cel" ? "°C" : quantity.unit === "raw" ? "raw" : quantity.unit || "";
  return `${formatted}${unit ? ` ${unit}` : ""}`;
}

function environmentSpeech(environment, language) {
  const parts = [];
  for (const sensor of environment?.items || []) {
    const keys = metricDefinitions[sensor.type] || [];
    for (const metric of keys) {
      const quantity = sensor.quantities?.[metric.key];
      if (!isUsableQuantity(quantity)) continue;
      if (metric.key === "door_open") {
        if (![0, 1].includes(quantity.value)) continue;
        parts.push(
          language === "en-US"
            ? `the door is ${quantity.value === 1 ? "open" : "closed"}`
            : `cửa ${quantity.value === 1 ? "đang mở" : "đang đóng"}`,
        );
      } else if (metric.key === "temperature") {
        parts.push(language === "en-US" ? `temperature ${quantity.value} degrees Celsius` : `nhiệt độ ${quantity.value} độ C`);
      } else if (metric.key === "humidity") {
        parts.push(language === "en-US" ? `humidity ${quantity.value} percent` : `độ ẩm ${quantity.value} phần trăm`);
      } else if (metric.key === "light") {
        parts.push(language === "en-US" ? `light raw value ${quantity.value}` : `giá trị ánh sáng raw ${quantity.value}`);
      }
    }
  }
  if (parts.length === 0) {
    return language === "en-US"
      ? "There is no fresh, valid sensor data available right now."
      : "Hiện chưa có dữ liệu cảm biến mới và hợp lệ để trả lời.";
  }
  return language === "en-US"
    ? `Here is the latest environment snapshot: ${parts.join(", ")}.`
    : `Thông tin môi trường mới nhất: ${parts.join(", ")}.`;
}

function commandSpeech(command, language) {
  const status = command?.executed_status;
  const action = language === "en-US"
    ? intentLabelsEn[command?.intent] || "the requested action"
    : intentLabels[command?.intent] || `${command?.requested_state || "theo yêu cầu"}`;
  const device = language === "en-US"
    ? command?.device_id || "the device"
    : command?.device_id || "thiết bị";
  if (status === "SUCCEEDED") {
    return language === "en-US"
      ? `The device ${device} confirmed: ${action}.`
      : `Thiết bị ${device} đã xác nhận thực hiện lệnh ${action}.`;
  }
  if (status === "FAILED" || status === "REJECTED") {
    return language === "en-US"
      ? "The command was not completed. Please check the device status."
      : "Lệnh chưa được thực hiện thành công. Bạn hãy kiểm tra trạng thái thiết bị.";
  }
  return language === "en-US"
    ? "The command result is not confirmed yet. I will not send it again automatically."
    : "Hiện chưa xác nhận được kết quả lệnh. Mi-chan sẽ không tự động gửi lại lệnh.";
}

function environmentTime(value) {
  if (!value) return "—";
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? "—" : date.toLocaleString("vi-VN");
}

export default function VoicePage() {
  const [state, setState] = useState("ready");
  const [interim, setInterim] = useState("");
  const [transcript, setTranscript] = useState("");
  const [result, setResult] = useState(null);
  const [errorMessage, setErrorMessage] = useState("");
  const [retryable, setRetryable] = useState(false);
  const [commandPolling, setCommandPolling] = useState(false);
  const [commandRefreshLoading, setCommandRefreshLoading] = useState(false);
  const [hasSpeechResponse, setHasSpeechResponse] = useState(false);
  const [supported] = useState(() => Boolean(getSpeechRecognition()));
  const [ttsEnabled, setTtsEnabled] = useState(false);
  const [ttsSettingsLoading, setTtsSettingsLoading] = useState(true);
  const [voiceLanguage, setVoiceLanguage] = useState("vi-VN");
  const recognitionRef = useRef(null);
  const stateRef = useRef("ready");
  const isMountedRef = useRef(true);
  const ttsEnabledRef = useRef(false);
  const voiceLanguageRef = useRef("vi-VN");
  const lastRequestRef = useRef(null);
  const pollControllerRef = useRef(null);
  const announcedCommandStatesRef = useRef(new Set());
  const speechTextRef = useRef("");

  function changeState(nextState) {
    stateRef.current = nextState;
    setState(nextState);
  }

  function speak(text, key = null) {
    if (!text) return;
    speechTextRef.current = text;
    setHasSpeechResponse(true);
    if (!ttsEnabledRef.current || typeof window === "undefined" || !("speechSynthesis" in window)) return;
    if (key && announcedCommandStatesRef.current.has(key)) return;
    if (key) announcedCommandStatesRef.current.add(key);
    window.speechSynthesis.cancel();
    const utterance = new SpeechSynthesisUtterance(text);
    utterance.lang = voiceLanguageRef.current;
    window.speechSynthesis.speak(utterance);
  }

  function updateCommand(command) {
    if (!isMountedRef.current) return;
    setResult({ kind: "COMMAND", command });
    if (UNRESOLVED_STATUSES.has(command.executed_status)) {
      changeState("waiting");
      return;
    }
    if (command.executed_status === "SUCCEEDED") changeState("completed");
    else changeState("error");
    const speech = commandSpeech(command, voiceLanguageRef.current);
    speak(speech, `${command.cmd_id}:${command.executed_status}`);
  }

  async function monitorCommand(initialCommand) {
    if (!initialCommand?.cmd_id || !UNRESOLVED_STATUSES.has(initialCommand.executed_status)) return;
    pollControllerRef.current?.abort();
    const controller = new AbortController();
    pollControllerRef.current = controller;
    setCommandPolling(true);
    setErrorMessage("");
    changeState("waiting");
    let current = initialCommand;

    try {
      for (let attempt = 0; attempt < COMMAND_POLL_ATTEMPTS; attempt += 1) {
        const continued = await waitFor(COMMAND_POLL_INTERVAL_MS, controller.signal);
        if (!continued || controller.signal.aborted) return;
        current = await commandService.getCommand(initialCommand.cmd_id, { signal: controller.signal });
        if (!isMountedRef.current || controller.signal.aborted) return;
        setResult({ kind: "COMMAND", command: current });
        if (!UNRESOLVED_STATUSES.has(current.executed_status)) {
          updateCommand(current);
          return;
        }
      }
      if (isMountedRef.current && !controller.signal.aborted) {
        setResult({ kind: "COMMAND", command: current });
        changeState("waiting");
        setErrorMessage("Backend vẫn chưa có kết quả cuối. Bạn có thể kiểm tra trạng thái lại; không gửi lại lệnh bằng request ID mới.");
      }
    } catch (error) {
      if (!isMountedRef.current || controller.signal.aborted || error?.code === "REQUEST_ABORTED") return;
      setErrorMessage(`Không thể cập nhật trạng thái command: ${getVoiceErrorMessage(error)}`);
      changeState("waiting");
    } finally {
      if (isMountedRef.current && pollControllerRef.current === controller) {
        setCommandPolling(false);
      }
    }
  }

  useEffect(() => {
    isMountedRef.current = true;
    return () => {
      isMountedRef.current = false;
      pollControllerRef.current?.abort();
      if (recognitionRef.current) {
        recognitionRef.current.onresult = null;
        recognitionRef.current.onerror = null;
        recognitionRef.current.onend = null;
        try {
          recognitionRef.current.abort();
        } catch {
          /* browser may already have stopped */
        }
      }
      if (typeof window !== "undefined" && window.speechSynthesis) window.speechSynthesis.cancel();
    };
  }, []);

  useEffect(() => {
    const applyPreferences = (preferences) => {
      const voice = preferences?.voice || {};
      const enabled = voice.ttsEnabled === true;
      const language = ["vi-VN", "en-US"].includes(voice.language) ? voice.language : "vi-VN";
      ttsEnabledRef.current = enabled;
      voiceLanguageRef.current = language;
      setTtsEnabled(enabled);
      setVoiceLanguage(language);
      setTtsSettingsLoading(false);
      if (!enabled && typeof window !== "undefined" && window.speechSynthesis) window.speechSynthesis.cancel();
    };
    const handlePreferencesUpdated = (event) => applyPreferences(event.detail || getLocalPreferences());
    window.addEventListener(LOCAL_PREFERENCES_UPDATED_EVENT, handlePreferencesUpdated);
    applyPreferences(getLocalPreferences());
    return () => window.removeEventListener(LOCAL_PREFERENCES_UPDATED_EVENT, handlePreferencesUpdated);
  }, []);

  async function processTranscript(text, requestId = null) {
    const cleanedText = String(text || "").trim();
    if (!cleanedText) {
      setErrorMessage("Mình chưa nghe được câu lệnh. Bạn hãy thử lại nhé.");
      changeState("error");
      return;
    }
    let clientRequestId = requestId;
    if (!clientRequestId) {
      try {
        clientRequestId = createClientRequestId();
      } catch (error) {
        setErrorMessage(error.message);
        changeState("error");
        return;
      }
      lastRequestRef.current = { text: cleanedText, clientRequestId };
    }
    setTranscript(cleanedText);
    setInterim("");
    setResult(null);
    setErrorMessage("");
    setRetryable(false);
    speechTextRef.current = "";
    setHasSpeechResponse(false);
    changeState("processing");

    try {
      const response = await voiceService.processCommand(cleanedText, clientRequestId);
      if (!isMountedRef.current) return;
      if (response.kind === "MOCK_LEGACY") {
        const data = response.data;
        setResult({ kind: "MOCK_LEGACY", data });
        changeState(data?.executed ? "completed" : "error");
        if (data?.message) speak(data.message);
        return;
      }
      if (response.kind === "ENV_STATUS") {
        setResult(response);
        changeState("completed");
        speak(environmentSpeech(response.environment, voiceLanguageRef.current));
        return;
      }
      if (response.kind === "COMMAND") {
        setResult(response);
        if (UNRESOLVED_STATUSES.has(response.command.executed_status)) {
          await monitorCommand(response.command);
        } else {
          updateCommand(response.command);
        }
        return;
      }
      throw new Error("Backend trả về loại Voice result không được hỗ trợ.");
    } catch (error) {
      if (!isMountedRef.current) return;
      setErrorMessage(getVoiceErrorMessage(error));
      const canRetry = canRetryVoiceRequest(error);
      setRetryable(canRetry);
      changeState("error");
    }
  }

  function retryLastRequest() {
    const previous = lastRequestRef.current;
    if (!previous || !retryable) return;
    void processTranscript(previous.text, previous.clientRequestId);
  }

  async function refreshCommandStatus() {
    const commandId = result?.kind === "COMMAND" ? result.command?.cmd_id : null;
    if (!commandId || commandRefreshLoading) return;
    setCommandRefreshLoading(true);
    setErrorMessage("");
    try {
      const latest = await commandService.getCommand(commandId);
      if (!isMountedRef.current) return;
      updateCommand(latest);
      if (UNRESOLVED_STATUSES.has(latest.executed_status)) {
        setErrorMessage("Command vẫn đang PENDING/UNKNOWN. Bạn có thể kiểm tra lại sau; không gửi lại hành động với request ID mới.");
      }
    } catch (error) {
      if (isMountedRef.current) setErrorMessage(`Không thể kiểm tra trạng thái command: ${getVoiceErrorMessage(error)}`);
    } finally {
      if (isMountedRef.current) setCommandRefreshLoading(false);
    }
  }

  useRealtimeInvalidation(["command.updated"], () => {
    if (result?.kind === "COMMAND" && result.command?.cmd_id) {
      void refreshCommandStatus();
    }
  });

  function startListening() {
    const SpeechRecognition = getSpeechRecognition();
    if (!SpeechRecognition) {
      setErrorMessage("Trình duyệt này chưa hỗ trợ nhận diện giọng nói. Hãy thử Chrome hoặc Edge mới nhất.");
      changeState("error");
      return;
    }
    if (["listening", "processing", "waiting"].includes(stateRef.current) || retryable) return;

    pollControllerRef.current?.abort();
    setCommandPolling(false);
    setInterim("");
    setTranscript("");
    setResult(null);
    setErrorMessage("");
    setRetryable(false);
    speechTextRef.current = "";
    setHasSpeechResponse(false);
    lastRequestRef.current = null;
    changeState("listening");

    const recognition = new SpeechRecognition();
    recognitionRef.current = recognition;
    recognition.lang = voiceLanguageRef.current;
    recognition.continuous = false;
    recognition.interimResults = true;
    recognition.maxAlternatives = 1;
    let finalText = "";
    let recognitionFailed = false;

    recognition.onresult = (event) => {
      let interimText = "";
      for (let i = event.resultIndex; i < event.results.length; i += 1) {
        const recognizedText = event.results[i][0]?.transcript || "";
        if (event.results[i].isFinal) finalText += recognizedText;
        else interimText += recognizedText;
      }
      if (isMountedRef.current) {
        setInterim(interimText);
        if (finalText.trim()) setTranscript(finalText.trim());
      }
    };
    recognition.onerror = (event) => {
      if (!isMountedRef.current) return;
      recognitionFailed = true;
      const messages = {
        "not-allowed": "Bạn chưa cấp quyền microphone cho trang web.",
        "service-not-allowed": "Dịch vụ nhận diện giọng nói không được phép sử dụng.",
        "no-speech": "Không phát hiện giọng nói. Bạn hãy thử lại nhé.",
        "audio-capture": "Không tìm thấy microphone hoặc microphone đang gặp sự cố.",
        network: "Dịch vụ nhận diện giọng nói trong trình duyệt gặp lỗi mạng.",
      };
      setErrorMessage(messages[event.error] || `Nhận diện giọng nói thất bại (${event.error || "unknown"}).`);
      setInterim("");
      changeState("error");
    };
    recognition.onend = () => {
      if (!isMountedRef.current || recognitionFailed) return;
      if (stateRef.current === "listening") {
        if (finalText.trim()) void processTranscript(finalText);
        else {
          setErrorMessage("Mình chưa nhận được câu lệnh hoàn chỉnh. Bạn hãy thử lại nhé.");
          changeState("error");
        }
      }
    };

    try {
      recognition.start();
    } catch (error) {
      setErrorMessage(error?.message || "Không thể khởi động microphone. Hãy thử lại.");
      changeState("error");
    }
  }

  function replayResponse() {
    if (!ttsEnabledRef.current || !hasSpeechResponse || typeof window === "undefined" || !("speechSynthesis" in window)) return;
    window.speechSynthesis.cancel();
    const utterance = new SpeechSynthesisUtterance(speechTextRef.current);
    utterance.lang = voiceLanguageRef.current;
    window.speechSynthesis.speak(utterance);
  }

  const meta = stateMeta[state];
  const canStart = !["listening", "processing", "waiting"].includes(state) && !retryable;
  const activeCommand = result?.kind === "COMMAND" ? result.command : null;
  const activeCommandStatus = activeCommand ? commandStatusMeta[activeCommand.executed_status] : null;
  const environment = result?.kind === "ENV_STATUS" ? result.environment : null;

  return (
    <div className="p-6 flex flex-col items-center gap-6 max-w-2xl mx-auto">
      <div className={`text-xs font-medium mono px-3 py-1.5 rounded-full border ${meta.badge} ${meta.color}`}>
        ● {meta.label}
      </div>

      <div role="status" className={`text-[11px] px-3 py-1.5 rounded-full border ${ttsSettingsLoading ? "border-white/10 bg-white/5 text-slate-400" : ttsEnabled ? "border-green-500/20 bg-green-500/10 text-green-300" : "border-yellow-500/20 bg-yellow-500/10 text-yellow-300"}`}>
        {ttsSettingsLoading ? "Đang tải tùy chọn giọng nói…" : ttsEnabled ? `TTS đang bật · ${voiceLanguage}` : `TTS đang tắt · ${voiceLanguage}`}
      </div>

      <div className="text-center text-xs text-slate-500 -mt-3">
        Microphone được nhận diện trong trình duyệt; Backend chỉ nhận phần văn bản đã nhận diện.
      </div>

      <div className="relative flex items-center justify-center mt-4">
        {state === "listening" && (
          <>
            <div className="absolute w-36 h-36 rounded-full border border-cyan-400/30 pulse-ring" />
            <div className="absolute w-44 h-44 rounded-full border border-cyan-400/20 pulse-ring" style={{ animationDelay: "0.5s" }} />
          </>
        )}
        <button
          type="button"
          onClick={startListening}
          disabled={!canStart}
          aria-label="Bắt đầu nói với Mi-chan"
          className={`w-28 h-28 rounded-full flex items-center justify-center transition-all duration-300 shadow-2xl disabled:cursor-not-allowed disabled:opacity-50 ${state === "listening" ? "bg-cyan-500 shadow-cyan-500/40 scale-110" : state === "processing" ? "bg-yellow-500/80 shadow-yellow-500/30" : state === "completed" ? "bg-green-500/80 shadow-green-500/30" : state === "error" ? "bg-red-500/15 border-2 border-red-500/40 hover:border-red-400" : "bg-[#162040] border-2 border-cyan-500/40 hover:border-cyan-400 hover:shadow-cyan-500/20 cursor-pointer"}`}
        >
          {state === "listening" ? (
            <div className="flex items-end gap-0.5 h-8">{[3, 5, 7, 5, 3].map((height, i) => <div key={i} className="mic-bar w-1.5 bg-white rounded-full" style={{ height: `${height * 4}px`, animationDelay: `${i * 0.1}s` }} />)}</div>
          ) : state === "processing" || commandPolling ? (
            <span className="w-8 h-8 border-2 border-white/40 border-t-white rounded-full animate-spin" />
          ) : state === "completed" ? (
            <span className="text-white text-3xl">✓</span>
          ) : (
            <span className="w-10 h-10 text-cyan-400"><MicIconLg /></span>
          )}
        </button>
      </div>

      {!supported && <div className="w-full rounded-xl border border-amber-500/30 bg-amber-500/10 p-4 text-sm text-amber-200">Trình duyệt hiện tại chưa hỗ trợ Speech Recognition. Hãy thử Chrome hoặc Edge mới nhất để dùng microphone.</div>}

      {(interim || transcript) && (
        <div className="w-full rounded-2xl bg-[#162040] border border-white/5 p-5">
          <p className="text-[10px] text-slate-500 uppercase tracking-wider mb-2">{state === "listening" && interim ? "Đang nhận diện" : "Câu lệnh nhận diện được"}</p>
          <p className="text-white font-medium italic">“{interim || transcript}”</p>
        </div>
      )}

      {activeCommand && (
        <div className="w-full rounded-2xl bg-[#162040] border border-cyan-500/20 p-5 space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <p className="text-[10px] text-cyan-400 uppercase tracking-wider font-medium">Voice · Backend v1.0.0</p>
            {activeCommandStatus && <span className={`text-[10px] px-2.5 py-1 rounded-full border ${activeCommandStatus.style}`}>{activeCommandStatus.label}</span>}
          </div>
          <div className="grid grid-cols-2 gap-3">
            <div className="rounded-xl bg-[#0f1629] p-3">
              <p className="text-[10px] text-slate-500 mb-1">Ý định nhận diện</p>
              <p className="mono text-cyan-400 font-bold break-words">{intentLabels[activeCommand.intent] || activeCommand.intent}</p>
            </div>
            <div className="rounded-xl bg-[#0f1629] p-3">
              <p className="text-[10px] text-slate-500 mb-1">Nguồn nhận diện</p>
              <p className="mono text-white font-bold break-words">{activeCommand.recognition_source || "—"}</p>
            </div>
            <div className="rounded-xl bg-[#0f1629] p-3">
              <p className="text-[10px] text-slate-500 mb-1">Độ tin cậy</p>
              <p className="mono text-white font-bold">{typeof activeCommand.confidence_score === "number" ? `${Math.round(activeCommand.confidence_score * 100)}%` : "Không được cung cấp"}</p>
            </div>
            <div className="rounded-xl bg-[#0f1629] p-3">
              <p className="text-[10px] text-slate-500 mb-1">Thiết bị / trạng thái yêu cầu</p>
              <p className="mono text-white font-bold break-words">{activeCommand.device_id} · {activeCommand.requested_state}</p>
            </div>
          </div>
          {activeCommand.error_code && <p className="text-xs text-red-300">Chi tiết: {errorCodeLabels[activeCommand.error_code] || activeCommand.error_code}</p>}
          {activeCommand.executed_status === "PENDING" && <p className="text-xs text-slate-300">Backend đã tiếp nhận lệnh. Thiết bị chưa được xác nhận đã đổi trạng thái.</p>}
          {activeCommand.executed_status === "UNKNOWN" && <p className="text-xs text-amber-200">Chưa có bằng chứng kết quả cuối. Không gửi lại hành động bằng request ID mới.</p>}
          {UNRESOLVED_STATUSES.has(activeCommand.executed_status) && (
            <button type="button" onClick={refreshCommandStatus} disabled={commandRefreshLoading || commandPolling} className="rounded-lg border border-cyan-500/30 px-3 py-2 text-xs text-cyan-200 hover:bg-cyan-500/10 disabled:opacity-50">
              {commandRefreshLoading || commandPolling ? "Đang kiểm tra…" : "Kiểm tra trạng thái command"}
            </button>
          )}
          <button type="button" onClick={replayResponse} disabled={!ttsEnabled || ttsSettingsLoading || !hasSpeechResponse} className="text-xs text-slate-400 hover:text-slate-200 flex items-center gap-2 disabled:cursor-not-allowed disabled:opacity-40">
            <span className="w-3 h-3"><SpeakerIcon /></span> Phát lại phản hồi
          </button>
        </div>
      )}

      {environment && (
        <div className="w-full rounded-2xl bg-[#162040] border border-cyan-500/20 p-5 space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <p className="text-[10px] text-cyan-400 uppercase tracking-wider font-medium">Ảnh chụp môi trường từ Backend</p>
            <span className="text-[10px] text-slate-500">Tối đa {environment.max_sensor_age_seconds}s</span>
          </div>
          <p className="text-xs text-slate-400">Đánh giá lúc: {environmentTime(environment.evaluated_at)}</p>
          {environment.items.length === 0 ? (
            <p className="text-sm text-amber-200">Backend chưa có cảm biến trong snapshot hiện tại.</p>
          ) : (
            <div className="space-y-3">
              {environment.items.map((sensor) => (
                <div key={sensor.sensor_id} className="rounded-xl bg-[#0f1629] p-3">
                  <div className="flex flex-wrap items-center justify-between gap-2 mb-2">
                    <p className="text-sm text-white font-medium">{sensor.name}</p>
                    <span className="text-[10px] text-slate-500">{sensor.type} · {sensor.sensor_id}</span>
                  </div>
                  <div className="grid grid-cols-2 gap-2">
                    {(metricDefinitions[sensor.type] || []).map((metric) => {
                      const quantity = sensor.quantities?.[metric.key];
                      return (
                        <div key={metric.key} className="rounded-lg bg-white/5 p-2">
                          <p className="text-[10px] text-slate-500">{metric.label}</p>
                          <p className={`text-sm font-semibold ${isUsableQuantity(quantity) ? "text-cyan-200" : "text-amber-200"}`}>{quantityDisplay(quantity, metric.key, voiceLanguage)}</p>
                          <p className="text-[9px] text-slate-600 mt-1">{quantity?.freshness || "UNKNOWN"} · {quantity?.quality || "UNKNOWN"}</p>
                        </div>
                      );
                    })}
                  </div>
                </div>
              ))}
            </div>
          )}
          <button type="button" onClick={replayResponse} disabled={!ttsEnabled || ttsSettingsLoading || !hasSpeechResponse} className="text-xs text-slate-400 hover:text-slate-200 flex items-center gap-2 disabled:cursor-not-allowed disabled:opacity-40">
            <span className="w-3 h-3"><SpeakerIcon /></span> Phát lại phản hồi
          </button>
        </div>
      )}

      {result?.kind === "MOCK_LEGACY" && (
        <div className="w-full rounded-2xl bg-[#162040] border border-amber-500/20 p-5 space-y-3">
          <p className="text-[10px] text-amber-300 uppercase tracking-wider font-medium">Voice · Mock API</p>
          <p className="text-sm text-white">{result.data?.message || "Mock API đã xử lý câu lệnh."}</p>
          <p className="text-xs text-slate-400">Ý định: {result.data?.intent || "—"} · Độ tin cậy: {typeof result.data?.confidence === "number" ? `${Math.round(result.data.confidence * 100)}%` : "—"}</p>
          <p className="text-[10px] text-amber-200">Đây là kết quả mô phỏng, không phải bằng chứng thiết bị thực thi.</p>
          <button type="button" onClick={replayResponse} disabled={!ttsEnabled || ttsSettingsLoading || !hasSpeechResponse} className="text-xs text-slate-400 hover:text-slate-200 flex items-center gap-2 disabled:cursor-not-allowed disabled:opacity-40"><span className="w-3 h-3"><SpeakerIcon /></span> Phát lại phản hồi</button>
        </div>
      )}

      {errorMessage && (
        <div role={state === "waiting" ? "status" : "alert"} className={`w-full rounded-xl border p-4 text-sm ${state === "waiting" ? "border-amber-500/30 bg-amber-500/10 text-amber-100" : "border-red-500/30 bg-red-500/10 text-red-200"}`}>
          {errorMessage}
          {retryable && <button type="button" onClick={retryLastRequest} className="mt-3 block rounded-lg border border-amber-300/30 px-3 py-2 text-xs text-amber-100 hover:bg-amber-500/10">Gửi lại cùng yêu cầu (giữ nguyên request ID)</button>}
        </div>
      )}

      <p className="text-xs text-slate-500 text-center">
        {state === "ready" || state === "completed" || state === "error" ? "Nhấn microphone rồi nói một câu lệnh." : state === "listening" ? "Mi-chan đang lắng nghe bạn…" : state === "waiting" ? "Đang chờ trạng thái có bằng chứng từ Backend/Gateway…" : "Đang xử lý câu lệnh, vui lòng chờ…"}
      </p>

      <div className="w-full rounded-xl border border-white/5 bg-[#0f1629] p-4">
        <p className="text-[10px] text-slate-500 uppercase tracking-wider mb-2">Câu lệnh dự phòng có thể thử</p>
        <ul className="text-sm text-slate-300 space-y-1.5">
          <li>• “Bật quạt” / “Tắt quạt”</li>
          <li>• “Bật đèn” / “Tắt đèn”</li>
          <li>• “Mở cửa” / “Đóng cửa”</li>
          <li>• “Xem môi trường”</li>
        </ul>
        <p className="text-[10px] text-slate-500 mt-3">Khi NLP service không khả dụng, Backend chỉ dùng khớp chính xác các câu dự phòng trên; các câu diễn giải dài hơn có thể không được nhận diện.</p>
      </div>
    </div>
  );
}
