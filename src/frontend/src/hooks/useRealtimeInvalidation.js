import { useEffect, useRef } from "react";
import { REALTIME_INVALIDATION_EVENT } from "../services/realtimeService";

/** Subscribe a mounted page to invalidation types and refetch via its HTTP service. */
export function useRealtimeInvalidation(types, onInvalidate, enabled = true) {
  const callbackRef = useRef(onInvalidate);
  const typesKey = Array.isArray(types) ? [...new Set(types)].sort().join("|") : "";

  useEffect(() => {
    callbackRef.current = onInvalidate;
  }, [onInvalidate]);

  useEffect(() => {
    if (!enabled || !typesKey || typeof window === "undefined") return undefined;
    const acceptedTypes = new Set(typesKey.split("|"));

    const handleInvalidation = (event) => {
      const detail = event?.detail || {};
      const receivedTypes = Array.isArray(detail.types) ? detail.types : [];
      if (
        detail.resyncRequired === true ||
        receivedTypes.some((type) => acceptedTypes.has(type))
      ) {
        callbackRef.current?.(detail);
      }
    };

    window.addEventListener(REALTIME_INVALIDATION_EVENT, handleInvalidation);
    return () =>
      window.removeEventListener(REALTIME_INVALIDATION_EVENT, handleInvalidation);
  }, [enabled, typesKey]);
}
