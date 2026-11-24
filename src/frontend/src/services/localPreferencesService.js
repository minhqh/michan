const STORAGE_KEY = "michan:local-preferences:v1";
export const LOCAL_PREFERENCES_UPDATED_EVENT = "michan:local-preferences-updated";

export const DEFAULT_LOCAL_PREFERENCES = Object.freeze({
  voice: Object.freeze({ language: "vi-VN", ttsEnabled: true }),
  notifications: Object.freeze({
    temperatureAlerts: true,
    securityEvents: true,
    deviceOffline: true,
    aiRecommendations: true,
  }),
});

const SUPPORTED_LANGUAGES = new Set(["vi-VN", "en-US"]);

function normalizePreferences(value = {}) {
  const voice = value?.voice || {};
  const notifications = value?.notifications || {};
  return {
    voice: {
      language: SUPPORTED_LANGUAGES.has(voice.language)
        ? voice.language
        : DEFAULT_LOCAL_PREFERENCES.voice.language,
      ttsEnabled:
        typeof voice.ttsEnabled === "boolean"
          ? voice.ttsEnabled
          : DEFAULT_LOCAL_PREFERENCES.voice.ttsEnabled,
    },
    notifications: Object.fromEntries(
      Object.entries(DEFAULT_LOCAL_PREFERENCES.notifications).map(([key, fallback]) => [
        key,
        typeof notifications[key] === "boolean" ? notifications[key] : fallback,
      ]),
    ),
  };
}

export function getLocalPreferences() {
  if (typeof window === "undefined") return normalizePreferences();
  try {
    const raw = window.localStorage.getItem(STORAGE_KEY);
    return raw ? normalizePreferences(JSON.parse(raw)) : normalizePreferences();
  } catch {
    return normalizePreferences();
  }
}

export function updateLocalPreferences(patch) {
  const current = getLocalPreferences();
  const next = normalizePreferences({
    voice: { ...current.voice, ...(patch?.voice || {}) },
    notifications: { ...current.notifications, ...(patch?.notifications || {}) },
  });

  if (typeof window !== "undefined") {
    try {
      window.localStorage.setItem(STORAGE_KEY, JSON.stringify(next));
    } catch {
      // Private browsing or storage quota can block persistence; in-memory UI still updates.
    }
    window.dispatchEvent(
      new CustomEvent(LOCAL_PREFERENCES_UPDATED_EVENT, { detail: next }),
    );
  }

  return next;
}
