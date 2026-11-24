import { API_ENDPOINTS } from "../api/endpoints";
import { apiClient, isDeviceCommandsApiEnabled } from "../api/client";

function ensureCommandsEnabled() {
  if (!isDeviceCommandsApiEnabled) {
    const error = new Error("Devices & Commands Backend API chưa được bật.");
    error.code = "COMMANDS_API_DISABLED";
    throw error;
  }
}

function validateCommand(command) {
  const allowedStatuses = new Set([
    "PENDING",
    "SUCCEEDED",
    "FAILED",
    "REJECTED",
    "UNKNOWN",
  ]);
  if (
    !command ||
    typeof command.cmd_id !== "string" ||
    typeof command.device_id !== "string" ||
    !allowedStatuses.has(command.executed_status) ||
    !Number.isInteger(command.result_version)
  ) {
    throw new Error("Backend trả về Command DTO không đúng contract v1.0.0.");
  }
  return command;
}

async function readCommand(commandId, { signal } = {}) {
  ensureCommandsEnabled();
  const response = await apiClient.request(
    API_ENDPOINTS.commands.detail(commandId),
    { method: "GET", signal },
  );
  return validateCommand(response);
}

export const commandService = {
  async createManualCommand({ clientRequestId, deviceId, requestedState }) {
    ensureCommandsEnabled();
    const payload = {
      client_request_id: clientRequestId,
      device_id: deviceId,
      requested_state: requestedState,
    };

    try {
      const response = await apiClient.request(API_ENDPOINTS.commands.create, {
        method: "POST",
        body: payload,
      });
      return validateCommand(response);
    } catch (error) {
      // Persisted business rejections return 409 + cmd_id. Read the canonical
      // Command DTO instead of flattening it into a generic HTTP error.
      const commandId = error?.status === 409 ? error?.body?.cmd_id : null;
      if (typeof commandId === "string" && commandId) {
        return readCommand(commandId);
      }
      throw error;
    }
  },

  getCommand: readCommand,
};

export function createClientRequestId() {
  if (typeof crypto === "undefined" || typeof crypto.randomUUID !== "function") {
    throw new Error("Trình duyệt không hỗ trợ tạo UUID an toàn cho command.");
  }
  return crypto.randomUUID().toLowerCase();
}

export function isAmbiguousCommandError(error) {
  if (!error) return true;
  const status = Number(error.status || 0);
  // Deterministic rejection/authorization/validation responses are not retried.
  // 409 with cmd_id is resolved inside createManualCommand; 409 without it is
  // REQUEST_ID_CONFLICT and must not be retried with a changed payload.
  if ([401, 403, 404, 409, 422].includes(status)) return false;
  // Network failures, rate limiting, server errors and malformed success DTOs
  // can leave the client uncertain. Reconciliation must reuse the same UUID
  // and exact payload, and is only ever triggered by an explicit user click.
  return status === 0 || status === 429 || status >= 500;
}
