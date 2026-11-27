import { useEffect, useRef } from "react";
import { REALTIME_INVALIDATION_EVENT } from "../services/realtimeService";

const INVALIDATION_DEBOUNCE_MS = 250;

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
    let timer = null;
    let pendingDetail = null;

    const flushInvalidation = () => {
      timer = null;
      const detail = pendingDetail;
      pendingDetail = null;
      if (detail) callbackRef.current?.(detail);
    };

    const handleInvalidation = (event) => {
      const detail = event?.detail || {};
      const receivedTypes = Array.isArray(detail.types) ? detail.types : [];
      if (
        detail.resyncRequired !== true &&
        !receivedTypes.some((type) => acceptedTypes.has(type))
      ) {
        return;
      }

      const previousTypes = Array.isArray(pendingDetail?.types)
        ? pendingDetail.types
        : [];
      pendingDetail = {
        ...(pendingDetail || {}),
        ...detail,
        types: [...new Set([...previousTypes, ...receivedTypes])],
        resyncRequired:
          pendingDetail?.resyncRequired === true || detail.resyncRequired === true,
      };

      if (timer !== null) window.clearTimeout(timer);
      timer = window.setTimeout(flushInvalidation, INVALIDATION_DEBOUNCE_MS);
    };

    window.addEventListener(REALTIME_INVALIDATION_EVENT, handleInvalidation);
    return () => {
      window.removeEventListener(REALTIME_INVALIDATION_EVENT, handleInvalidation);
      if (timer !== null) window.clearTimeout(timer);
    };
  }, [enabled, typesKey]);
}
