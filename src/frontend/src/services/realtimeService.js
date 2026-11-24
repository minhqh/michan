import { authService } from "./authService";
import { apiBaseUrl } from "../api/client";

export const REALTIME_INVALIDATION_EVENT = "michan:realtime-invalidation";

export const REALTIME_EVENT_TYPES = Object.freeze([
  "sensor.updated",
  "gateway.connection_changed",
  "device.updated",
  "command.updated",
  "settings.updated",
  "suggestion.updated",
  "alert.updated",
]);

const RECONNECT_BASE_MS = 1000;
const RECONNECT_MAX_MS = 30000;
const INVALIDATION_BATCH_MS = 300;

export function buildRealtimeUrl(baseUrl = apiBaseUrl) {
  const url = new URL(baseUrl);
  if (url.protocol === "https:") url.protocol = "wss:";
  else if (url.protocol === "http:") url.protocol = "ws:";
  else throw new Error("Realtime yêu cầu Backend dùng HTTP(S).");

  const basePath = url.pathname.replace(/\/+$/, "");
  url.pathname = `${basePath}/api/v1/events`.replace(/^\/\/+/u, "/");
  url.search = "";
  url.hash = "";
  return url.toString();
}

function publishInvalidation(types, resyncRequired = false) {
  if (typeof window === "undefined") return;
  window.dispatchEvent(
    new CustomEvent(REALTIME_INVALIDATION_EVENT, {
      detail: {
        types: [...new Set(types)],
        resyncRequired,
      },
    }),
  );
}

/**
 * Opens the browser-to-Backend invalidation socket.
 * The opaque session token is sent only in the first WebSocket frame, never in
 * the URL, query string, browser storage or logs. Events are invalidations only;
 * pages must reload authoritative state through their HTTP services.
 */
export function connectRealtime({ token, baseUrl = apiBaseUrl, onStatus } = {}) {
  let stopped = false;
  let socket = null;
  let reconnectTimer = null;
  let invalidationTimer = null;
  let reconnectAttempt = 0;
  const pendingTypes = new Set();

  const setStatus = (status) => {
    if (stopped) return;
    queueMicrotask(() => {
      if (!stopped) onStatus?.(status);
    });
  };

  const clearInvalidationTimer = () => {
    if (invalidationTimer !== null) {
      window.clearTimeout(invalidationTimer);
      invalidationTimer = null;
    }
  };

  const flushInvalidations = () => {
    clearInvalidationTimer();
    if (stopped || pendingTypes.size === 0) return;
    const types = [...pendingTypes];
    pendingTypes.clear();
    publishInvalidation(types, false);
  };

  const queueInvalidation = (type) => {
    if (!REALTIME_EVENT_TYPES.includes(type)) return;
    pendingTypes.add(type);
    if (invalidationTimer === null) {
      invalidationTimer = window.setTimeout(
        flushInvalidations,
        INVALIDATION_BATCH_MS,
      );
    }
  };

  const dispatchResync = () => {
    pendingTypes.clear();
    clearInvalidationTimer();
    publishInvalidation(REALTIME_EVENT_TYPES, true);
  };

  const stop = () => {
    if (stopped) return;
    stopped = true;
    if (reconnectTimer !== null) {
      window.clearTimeout(reconnectTimer);
      reconnectTimer = null;
    }
    clearInvalidationTimer();
    pendingTypes.clear();
    const current = socket;
    socket = null;
    if (current && current.readyState < WebSocket.CLOSING) {
      current.close(1000, "CLIENT_STOPPED");
    }
  };

  const expireSession = () => {
    if (stopped) return;
    stop();
    if (typeof window !== "undefined") {
      window.dispatchEvent(new CustomEvent("michan:auth-expired"));
    }
  };

  const scheduleReconnect = () => {
    if (stopped || reconnectTimer !== null) return;
    const exponential = Math.min(
      RECONNECT_BASE_MS * 2 ** reconnectAttempt,
      RECONNECT_MAX_MS,
    );
    reconnectAttempt += 1;
    const jittered = Math.round(exponential * (0.85 + Math.random() * 0.3));
    setStatus("reconnecting");
    reconnectTimer = window.setTimeout(() => {
      reconnectTimer = null;
      openSocket();
    }, jittered);
  };

  const verifySessionAfterPolicyClose = async (closeEvent) => {
    if (closeEvent.reason === "SESSION_INVALID") {
      expireSession();
      return;
    }

    if (closeEvent.reason === "HEARTBEAT_TIMEOUT") {
      scheduleReconnect();
      return;
    }

    // 1008 also covers Origin/protocol policy failures. Verify the HTTP session
    // before deciding whether to ask the user to sign in again. A valid HTTP
    // session plus a rejected socket is shown as a Realtime configuration error.
    try {
      await authService.getCurrentUser();
      if (!stopped) setStatus("error");
    } catch (error) {
      if (error?.status === 401 || error?.code === "SESSION_INVALID") {
        expireSession();
      } else {
        scheduleReconnect();
      }
    }
  };

  function openSocket() {
    if (stopped) return;
    if (typeof WebSocket === "undefined") {
      setStatus("error");
      return;
    }

    setStatus(reconnectAttempt > 0 ? "reconnecting" : "connecting");
    let nextSocket;
    try {
      nextSocket = new WebSocket(buildRealtimeUrl(baseUrl));
    } catch {
      setStatus("error");
      return;
    }
    socket = nextSocket;

    nextSocket.onopen = () => {
      if (stopped || socket !== nextSocket) return;
      setStatus("authenticating");
      try {
        nextSocket.send(
          JSON.stringify({ type: "authenticate", access_token: token }),
        );
      } catch {
        nextSocket.close();
      }
    };

    nextSocket.onmessage = (messageEvent) => {
      if (stopped || socket !== nextSocket) return;
      let frame;
      try {
        frame = JSON.parse(messageEvent.data);
      } catch {
        return;
      }
      if (!frame || typeof frame !== "object" || Array.isArray(frame)) return;

      if (frame.type === "ping") {
        if (nextSocket.readyState === WebSocket.OPEN) {
          try {
            nextSocket.send(JSON.stringify({ type: "pong" }));
          } catch {
            nextSocket.close();
          }
        }
        return;
      }

      if (frame.type === "ready") {
        reconnectAttempt = 0;
        setStatus("connected");
        if (frame.resync_required === true) dispatchResync();
        return;
      }

      // Backend envelopes carry one of the seven documented invalidation types.
      // Do not apply event data as state; refresh the relevant HTTP snapshot.
      queueInvalidation(frame.type);
    };

    nextSocket.onerror = () => {
      // Browsers expose no useful WebSocket error details. onclose handles retry.
    };

    nextSocket.onclose = (closeEvent) => {
      if (socket !== nextSocket) return;
      socket = null;
      if (stopped) return;

      if (closeEvent.code === 1008) {
        void verifySessionAfterPolicyClose(closeEvent);
        return;
      }
      scheduleReconnect();
    };
  }

  if (typeof token !== "string" || !token.trim()) {
    setStatus("error");
    return stop;
  }

  openSocket();
  return stop;
}
