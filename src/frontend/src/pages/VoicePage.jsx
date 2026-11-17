import { useEffect, useRef, useState } from "react";
import { MicIconLg, SpeakerIcon } from "../components/icons/Icons";
import { voiceService } from "../services/voiceService";
import {
  settingsService,
  SETTINGS_UPDATED_EVENT,
} from "../services/settingsService";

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

function getSpeechRecognition() {
  if (typeof window === "undefined") return null;
  return window.SpeechRecognition || window.webkitSpeechRecognition || null;
}

export default function VoicePage() {
  const [state, setState] = useState("ready");
  const [interim, setInterim] = useState("");
  const [transcript, setTranscript] = useState("");
  const [result, setResult] = useState(null);
  const [errorMessage, setErrorMessage] = useState("");
  const [supported] = useState(() => Boolean(getSpeechRecognition()));
  const [ttsEnabled, setTtsEnabled] = useState(false);
  const [ttsSettingsLoading, setTtsSettingsLoading] = useState(true);
  const [ttsSettingsError, setTtsSettingsError] = useState("");
  const recognitionRef = useRef(null);
  const stateRef = useRef("ready");
  const isMountedRef = useRef(true);
  const ttsEnabledRef = useRef(false);

  function changeState(nextState) {
    stateRef.current = nextState;
    setState(nextState);
  }

  useEffect(() => {
    isMountedRef.current = true;
    return () => {
      isMountedRef.current = false;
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
    };
  }, []);

  useEffect(() => {
    let isActive = true;
    let settingsRevision = 0;

    const applyTtsSetting = (value) => {
      const enabled = value === true;
      ttsEnabledRef.current = enabled;
      setTtsEnabled(enabled);
      setTtsSettingsError("");
      setTtsSettingsLoading(false);

      // Turning TTS off must also stop any utterance that is currently playing.
      if (!enabled && typeof window !== "undefined" && window.speechSynthesis) {
        window.speechSynthesis.cancel();
      }
    };

    const handleSettingsUpdated = (event) => {
      const nextSettings = event.detail;
      if (typeof nextSettings?.voice?.ttsEnabled !== "boolean") return;
      settingsRevision += 1;
      applyTtsSetting(nextSettings.voice.ttsEnabled);
    };

    window.addEventListener(SETTINGS_UPDATED_EVENT, handleSettingsUpdated);
    const revisionAtLoadStart = settingsRevision;

    settingsService
      .get()
      .then((response) => {
        if (!isActive || settingsRevision !== revisionAtLoadStart) return;
        if (response?.success === false) {
          throw new Error(
            response.error?.message || "Không thể tải cài đặt giọng nói.",
          );
        }

        const value = response?.data?.voice?.ttsEnabled;
        if (typeof value !== "boolean") {
          throw new Error("Thiếu cấu hình voice.ttsEnabled từ Settings.");
        }
        applyTtsSetting(value);
      })
      .catch((loadError) => {
        if (!isActive || settingsRevision !== revisionAtLoadStart) return;
        // Fail safe: do not speak automatically when the TTS preference
        // cannot be confirmed from Settings.
        ttsEnabledRef.current = false;
        setTtsEnabled(false);
        setTtsSettingsError(
          loadError?.message || "Không thể tải cài đặt giọng nói.",
        );
        setTtsSettingsLoading(false);
      });

    return () => {
      isActive = false;
      window.removeEventListener(SETTINGS_UPDATED_EVENT, handleSettingsUpdated);
    };
  }, []);

  async function processTranscript(text) {
    const cleanedText = text.trim();
    if (!cleanedText) {
      setErrorMessage("Mình chưa nghe được câu lệnh. Bạn hãy thử lại nhé.");
      changeState("error");
      return;
    }
    setTranscript(cleanedText);
    setInterim("");
    changeState("processing");
    setErrorMessage("");
    try {
      const response = await voiceService.processCommand(cleanedText);
      const data = response?.data;
      if (!data) throw new Error("Phản hồi từ dịch vụ không hợp lệ.");
      if (!isMountedRef.current) return;
      setResult(data);
      changeState(data.executed ? "completed" : "error");
      if (!data.executed && data.message) setErrorMessage(data.message);
      if (
        ttsEnabledRef.current &&
        data.message &&
        typeof window !== "undefined" &&
        "speechSynthesis" in window
      ) {
        window.speechSynthesis.cancel();
        const utterance = new SpeechSynthesisUtterance(data.message);
        utterance.lang = "vi-VN";
        window.speechSynthesis.speak(utterance);
      }
    } catch (error) {
      if (!isMountedRef.current) return;
      setErrorMessage(
        error?.message || "Không thể xử lý câu lệnh. Vui lòng thử lại.",
      );
      changeState("error");
    }
  }

  function startListening() {
    const SpeechRecognition = getSpeechRecognition();
    if (!SpeechRecognition) {
      setErrorMessage(
        "Trình duyệt này chưa hỗ trợ nhận diện giọng nói. Bạn hãy thử phiên bản Chrome hoặc Edge mới nhất.",
      );
      changeState("error");
      return;
    }
    if (stateRef.current === "listening" || stateRef.current === "processing")
      return;

    setInterim("");
    setTranscript("");
    setResult(null);
    setErrorMessage("");
    changeState("listening");

    const recognition = new SpeechRecognition();
    recognitionRef.current = recognition;
    recognition.lang = "vi-VN";
    recognition.continuous = false;
    recognition.interimResults = true;
    recognition.maxAlternatives = 1;
    let finalText = "";

    recognition.onresult = (event) => {
      let interimText = "";
      for (let i = event.resultIndex; i < event.results.length; i += 1) {
        const text = event.results[i][0]?.transcript || "";
        if (event.results[i].isFinal) finalText += text;
        else interimText += text;
      }
      if (isMountedRef.current) {
        setInterim(interimText);
        if (finalText.trim()) setTranscript(finalText.trim());
      }
    };
    recognition.onerror = (event) => {
      if (!isMountedRef.current) return;
      const messages = {
        "not-allowed": "Bạn chưa cấp quyền microphone cho trang web.",
        "service-not-allowed":
          "Dịch vụ nhận diện giọng nói không được phép sử dụng.",
        "no-speech": "Không phát hiện giọng nói. Bạn hãy thử nói rõ hơn nhé.",
        "audio-capture":
          "Không tìm thấy microphone hoặc microphone đang gặp sự cố.",
        network: "Dịch vụ nhận diện giọng nói gặp lỗi mạng.",
      };
      setErrorMessage(
        messages[event.error] ||
          `Nhận diện giọng nói thất bại (${event.error || "unknown"}).`,
      );
      setInterim("");
      changeState("error");
    };
    recognition.onend = () => {
      if (!isMountedRef.current) return;
      if (stateRef.current === "listening") {
        if (finalText.trim()) void processTranscript(finalText);
        else if (!errorMessage) {
          setErrorMessage(
            "Mình chưa nhận được câu lệnh hoàn chỉnh. Bạn hãy thử lại nhé.",
          );
          changeState("error");
        }
      }
    };

    try {
      recognition.start();
    } catch (error) {
      setErrorMessage(
        error?.message || "Không thể khởi động microphone. Hãy thử lại.",
      );
      changeState("error");
    }
  }

  function replayResponse() {
    if (
      !ttsEnabledRef.current ||
      !result?.message ||
      typeof window === "undefined" ||
      !("speechSynthesis" in window)
    ) {
      return;
    }

    window.speechSynthesis.cancel();
    const utterance = new SpeechSynthesisUtterance(result.message);
    utterance.lang = "vi-VN";
    window.speechSynthesis.speak(utterance);
  }

  const meta = stateMeta[state];
  const canStart = state !== "listening" && state !== "processing";

  return (
    <div className="p-6 flex flex-col items-center gap-6 max-w-2xl mx-auto">
      <div
        className={`text-xs font-medium mono px-3 py-1.5 rounded-full border ${meta.badge} ${meta.color}`}
      >
        ● {meta.label}
      </div>

      <div
        role="status"
        className={`text-[11px] px-3 py-1.5 rounded-full border ${
          ttsSettingsLoading
            ? "border-white/10 bg-white/5 text-slate-400"
            : ttsEnabled
              ? "border-green-500/20 bg-green-500/10 text-green-300"
              : "border-yellow-500/20 bg-yellow-500/10 text-yellow-300"
        }`}
      >
        {ttsSettingsLoading
          ? "Đang tải cài đặt phản hồi giọng nói…"
          : ttsEnabled
            ? "TTS đang bật theo Settings"
            : "TTS đang tắt theo Settings"}
      </div>
      {ttsSettingsError && (
        <p className="text-xs text-amber-300 text-center" role="alert">
          {ttsSettingsError} Phát lại giọng nói đã bị khóa để tuân thủ cài đặt an toàn.
        </p>
      )}

      <div className="relative flex items-center justify-center mt-4">
        {state === "listening" && (
          <>
            <div className="absolute w-36 h-36 rounded-full border border-cyan-400/30 pulse-ring" />
            <div
              className="absolute w-44 h-44 rounded-full border border-cyan-400/20 pulse-ring"
              style={{ animationDelay: "0.5s" }}
            />
          </>
        )}
        <button
          type="button"
          onClick={startListening}
          disabled={!canStart}
          aria-label="Bắt đầu nói với Mi-chan"
          className={`w-28 h-28 rounded-full flex items-center justify-center transition-all duration-300 shadow-2xl disabled:cursor-not-allowed
            ${
              state === "listening"
                ? "bg-cyan-500 shadow-cyan-500/40 scale-110"
                : state === "processing"
                  ? "bg-yellow-500/80 shadow-yellow-500/30"
                  : state === "completed"
                    ? "bg-green-500/80 shadow-green-500/30"
                    : state === "error"
                      ? "bg-red-500/15 border-2 border-red-500/40 hover:border-red-400"
                      : "bg-[#162040] border-2 border-cyan-500/40 hover:border-cyan-400 hover:shadow-cyan-500/20 cursor-pointer"
            }`}
        >
          {state === "listening" ? (
            <div className="flex items-end gap-0.5 h-8">
              {[3, 5, 7, 5, 3].map((height, i) => (
                <div
                  key={i}
                  className="mic-bar w-1.5 bg-white rounded-full"
                  style={{
                    height: `${height * 4}px`,
                    animationDelay: `${i * 0.1}s`,
                  }}
                />
              ))}
            </div>
          ) : state === "processing" ? (
            <span className="w-8 h-8 border-2 border-white/40 border-t-white rounded-full animate-spin" />
          ) : state === "completed" ? (
            <span className="text-white text-3xl">✓</span>
          ) : (
            <span className="w-10 h-10 text-cyan-400">
              <MicIconLg />
            </span>
          )}
        </button>
      </div>

      {!supported && (
        <div className="w-full rounded-xl border border-amber-500/30 bg-amber-500/10 p-4 text-sm text-amber-200">
          Trình duyệt hiện tại chưa hỗ trợ Speech Recognition. Bạn vẫn có thể
          xem giao diện, nhưng cần dùng trình duyệt tương thích để thử
          microphone.
        </div>
      )}

      {(interim || transcript) && (
        <div className="w-full rounded-2xl bg-[#162040] border border-white/5 p-5">
          <p className="text-[10px] text-slate-500 uppercase tracking-wider mb-2">
            {state === "listening" && interim
              ? "Đang nhận diện"
              : "Câu lệnh nhận diện được"}
          </p>
          <p className="text-white font-medium italic">
            “{interim || transcript}”
          </p>
        </div>
      )}

      {result && (
        <div className="w-full rounded-2xl bg-[#162040] border border-cyan-500/20 p-5 space-y-4">
          <p className="text-[10px] text-cyan-400 uppercase tracking-wider font-medium">
            AI · NLP Intent Recognition (Mock)
          </p>
          <div className="grid grid-cols-2 gap-4">
            <div className="rounded-xl bg-[#0f1629] p-3">
              <p className="text-[10px] text-slate-500 mb-1">Detected Intent</p>
              <p className="mono text-cyan-400 font-bold break-words">
                {result.intent}
              </p>
            </div>
            <div className="rounded-xl bg-[#0f1629] p-3">
              <p className="text-[10px] text-slate-500 mb-1">Confidence</p>
              <p
                className={`mono font-bold ${result.confidence >= 0.6 ? "text-green-400" : "text-red-400"}`}
              >
                {Math.round(result.confidence * 100)}%
              </p>
            </div>
          </div>
          <div
            className={`rounded-xl p-3 flex items-start gap-3 ${result.executed ? "bg-green-500/10 border border-green-500/20" : "bg-red-500/10 border border-red-500/20"}`}
          >
            <span
              className={
                result.executed
                  ? "text-green-400 mt-0.5"
                  : "text-red-400 mt-0.5"
              }
            >
              ●
            </span>
            <div className="min-w-0">
              <p
                className={`text-sm font-medium ${result.executed ? "text-green-300" : "text-red-300"}`}
              >
                {result.message}
              </p>
              {result.deviceId && (
                <p className="text-xs text-slate-400 mt-1">
                  Thiết bị: {result.deviceId}
                </p>
              )}
              {result.executed && result.status && (
                <p className="text-xs text-slate-400 mt-1">
                  Trạng thái mới: {result.status}
                </p>
              )}
              <button
                type="button"
                onClick={replayResponse}
                disabled={!ttsEnabled || ttsSettingsLoading}
                title={
                  ttsSettingsLoading
                    ? "Đang tải cài đặt TTS"
                    : !ttsEnabled
                      ? "Hãy bật TTS trong Settings để phát lại phản hồi"
                      : "Phát lại phản hồi bằng giọng nói"
                }
                aria-describedby="tts-replay-help"
                className="mt-3 text-xs text-slate-400 hover:text-slate-200 flex items-center gap-2 disabled:cursor-not-allowed disabled:opacity-40 disabled:hover:text-slate-400"
              >
                <span className="w-3 h-3">
                  <SpeakerIcon />
                </span>{" "}
                Phát lại phản hồi
              </button>
              {!ttsEnabled && !ttsSettingsLoading && (
                <p id="tts-replay-help" className="mt-1 text-[10px] text-slate-500">
                  Nút phát lại đang tắt vì TTS đã được tắt trong Settings.
                </p>
              )}
            </div>
          </div>
        </div>
      )}

      {errorMessage && (
        <div
          role="alert"
          className="w-full rounded-xl border border-red-500/30 bg-red-500/10 p-4 text-sm text-red-200"
        >
          {errorMessage}
        </div>
      )}

      <p className="text-xs text-slate-500 text-center">
        {state === "ready" || state === "completed" || state === "error"
          ? "Nhấn nút microphone rồi nói một câu lệnh bằng tiếng Việt."
          : state === "listening"
            ? "Mi-chan đang lắng nghe bạn…"
            : "Đang xử lý câu lệnh, vui lòng chờ…"}
      </p>
      <div className="w-full rounded-xl border border-white/5 bg-[#0f1629] p-4">
        <p className="text-[10px] text-slate-500 uppercase tracking-wider mb-2">
          Câu lệnh có thể thử
        </p>
        <ul className="text-sm text-slate-300 space-y-1.5">
          <li>• “Bật quạt giúp tôi” / “Tắt quạt”</li>
          <li>• “Mở cửa” / “Đóng cửa”</li>
          <li>• “Bật đèn cảnh báo” / “Tắt đèn cảnh báo”</li>
          <li>• “Nhiệt độ phòng hiện tại bao nhiêu?”</li>
        </ul>
      </div>
    </div>
  );
}
