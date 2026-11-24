import { API_ENDPOINTS } from "../api/endpoints";
import { apiClient, isVoiceApiEnabled } from "../api/client";

function validateVoiceResult(result) {
  if (!result || typeof result !== "object") {
    throw new Error("Backend trả về kết quả Voice không hợp lệ.");
  }

  if (result.kind === "COMMAND" && result.command) return result;
  if (
    result.kind === "ENV_STATUS" &&
    result.environment &&
    Array.isArray(result.environment.items)
  ) {
    return result;
  }

  throw new Error("Backend trả về Voice DTO không đúng contract v1.0.0.");
}

export const voiceService = {
  async processCommand(text, clientRequestId, { signal } = {}) {
    const normalizedText = String(text || "").trim();
    if (!normalizedText) throw new Error("Câu lệnh không được để trống.");
    if (!clientRequestId) throw new Error("Thiếu client request ID cho Voice.");

    const payload = {
      client_request_id: clientRequestId,
      text: normalizedText,
    };

    if (!isVoiceApiEnabled) {
      const legacy = await apiClient.post(
        API_ENDPOINTS.voice,
        payload,
        "processVoiceCommand",
        normalizedText,
      );
      return { kind: "MOCK_LEGACY", data: legacy?.data || legacy };
    }

    try {
      const result = await apiClient.request(API_ENDPOINTS.voice, {
        method: "POST",
        body: payload,
        signal,
      });
      return validateVoiceResult(result);
    } catch (error) {
      // A persisted REJECTED command is returned with HTTP 409 and an
      // application/json VoiceCommandResult body. Preserve that canonical DTO.
      if (error?.status === 409 && error?.body?.kind === "COMMAND") {
        return validateVoiceResult(error.body);
      }
      throw error;
    }
  },
};

export function getVoiceErrorMessage(error) {
  const messages = {
    VOICE_UNKNOWN: "Backend chưa nhận diện được ý định trong câu nói.",
    VOICE_LOW_CONFIDENCE: "Độ tin cậy nhận diện thấp. Bạn hãy nói rõ và ngắn gọn hơn.",
    VOICE_UNRECOGNIZED: "Backend không nhận diện được câu lệnh. Với chế độ dự phòng hiện tại, hãy dùng đúng một trong các câu mẫu tiếng Việt.",
    VOICE_DEVICE_AMBIGUOUS: "Backend không tìm được đúng một thiết bị phù hợp với ý định này trong catalog.",
    VOICE_IN_PROGRESS: "Yêu cầu Voice này vẫn đang được xử lý. Có thể kiểm tra lại bằng chính request ID hiện tại.",
    VOICE_INTERRUPTED: "Yêu cầu Voice trước bị gián đoạn. Không tự gửi lại bằng request ID mới để tránh thực thi trùng ngoài ý muốn.",
    GATEWAY_OFFLINE: "Gateway đang offline nên Backend không thể chuyển lệnh đến thiết bị.",
    GATEWAY_UNAVAILABLE: "Gateway chưa sẵn sàng nhận lệnh.",
    DEVICE_BUSY: "Thiết bị đang bận xử lý một lệnh khác.",
    DEVICE_RESULT_UNRESOLVED: "Kết quả lệnh trước chưa được xác định.",
    PRIORITY_BLOCKED: "Lệnh bị chặn bởi chính sách ưu tiên hoặc an toàn.",
    COMMAND_NOT_DISPATCHED: "Backend chưa chuyển được lệnh đến Gateway.",
    COMMAND_EXPIRED: "Lệnh đã hết hạn trước khi hoàn tất.",
    STORAGE_FULL: "Backend không còn dung lượng lưu trữ cho lệnh mới.",
    CLOCK_UNTRUSTED: "Đồng hồ Gateway chưa được xác thực; Backend từ chối điều khiển.",
    REQUEST_ID_CONFLICT: "Request ID đã được dùng với nội dung khác. Không thể dùng lại ID này cho câu lệnh hiện tại.",
    RATE_LIMITED: "Bạn thao tác quá nhanh. Hãy chờ theo Retry-After rồi thử lại cùng yêu cầu.",
    NETWORK_TIMEOUT: "Backend phản hồi quá thời gian chờ. Trạng thái tiếp nhận có thể chưa rõ; hãy dùng nút gửi lại cùng yêu cầu để đối soát an toàn.",
    NETWORK_ERROR: "Không thể kết nối Backend. Hãy kiểm tra kết nối trước khi gửi lại cùng yêu cầu.",
    COMMANDS_API_DISABLED: "Cần bật VITE_COMMANDS_API_ENABLED để theo dõi trạng thái lệnh.",
    VOICE_API_DISABLED: "Voice Backend API chưa được bật.",
  };

  return messages[error?.code] || error?.message || "Không thể xử lý câu lệnh Voice.";
}

export function canRetryVoiceRequest(error) {
  const status = Number(error?.status || 0);
  return (
    status === 0 ||
    status === 429 ||
    status >= 500 ||
    error?.code === "VOICE_IN_PROGRESS"
  );
}
