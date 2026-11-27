import { useCallback, useEffect, useRef, useState } from "react";
import Sidebar from "./components/layout/Sidebar";
import Header from "./components/layout/Header";
import DashboardPage from "./pages/DashboardPage";
import DevicesPage from "./pages/DevicesPage";
import VoicePage from "./pages/VoicePage";
import AlertsPage from "./pages/AlertsPage";
import HistoryPage from "./pages/HistoryPage";
import CommandHistoryPage from "./pages/CommandHistoryPage";
import SettingsPage from "./pages/SettingsPage";
import AdminUsersPage from "./pages/AdminUsersPage";
import LoginPage from "./pages/LoginPage";
import { alertService } from "./services/alertService";
import { authService } from "./services/authService";
import { connectRealtime } from "./services/realtimeService";
import {
  isAlertsSuggestionsApiEnabled,
  isDashboardApiEnabled,
  isDeviceCommandsApiEnabled,
  isHistoryApiEnabled,
  isMockApiEnabled,
  // isSettingsApiEnabled,
  isUsersApiEnabled,
  // isVoiceApiEnabled,
  isRealtimeApiEnabled,
  getAccessToken,
  apiBaseUrl,
} from "./api/client";

function getActiveAlertTotal(result) {
  if (Number.isInteger(result?.total) && result.total >= 0) {
    return result.total;
  }
  if (Array.isArray(result?.items)) return result.items.length;
  if (Array.isArray(result?.data)) return result.data.length;
  if (Array.isArray(result?.data?.alerts)) return result.data.alerts.length;
  return null;
}

export default function App() {
  const [screen, setScreen] = useState("dashboard");
  const [activeAlertCount, setActiveAlertCount] = useState(0);
  const [currentUser, setCurrentUser] = useState(null);
  const [realtimeStatus, setRealtimeStatus] = useState("disabled");
  const alertCountControllerRef = useRef(null);
  const canManageUsers =
    !isMockApiEnabled &&
    isUsersApiEnabled &&
    String(currentUser?.role || "").toUpperCase() === "ADMIN";
  const activeScreen =
    screen === "users" && !canManageUsers ? "dashboard" : screen;

  useEffect(() => {
    if (isMockApiEnabled) return undefined;

    const handleSessionExpired = () => setCurrentUser(null);
    window.addEventListener("michan:auth-expired", handleSessionExpired);
    return () =>
      window.removeEventListener("michan:auth-expired", handleSessionExpired);
  }, []);

  useEffect(() => {
    if (isMockApiEnabled || !isRealtimeApiEnabled || !currentUser) {
      return undefined;
    }

    const token = getAccessToken();
    if (!token) {
      window.dispatchEvent(new CustomEvent("michan:auth-expired"));
      return undefined;
    }

    return connectRealtime({
      token,
      baseUrl: apiBaseUrl,
      onStatus: setRealtimeStatus,
    });
  }, [currentUser]);

  const refreshAlertCount = useCallback(async () => {
    if (!isMockApiEnabled && !isAlertsSuggestionsApiEnabled) {
      setActiveAlertCount(0);
      return;
    }

    // Only the newest alert-count read is useful. Cancel an older read before
    // starting another one when realtime invalidations arrive close together.
    alertCountControllerRef.current?.abort();
    const controller = new AbortController();
    alertCountControllerRef.current = controller;

    try {
      const result = await alertService.getAlerts({
        status: "ACTIVE",
        limit: 1,
        offset: 0,
        signal: controller.signal,
      });
      if (controller.signal.aborted) return;
      const total = getActiveAlertTotal(result);
      if (total !== null) setActiveAlertCount(total);
    } catch (error) {
      if (error?.code === "REQUEST_ABORTED") return;
      // Keep the last known count while the Backend is temporarily unavailable.
    } finally {
      if (alertCountControllerRef.current === controller) {
        alertCountControllerRef.current = null;
      }
    }
  }, []);

  useEffect(() => {
    if (!currentUser || !isRealtimeApiEnabled) return undefined;
    let refreshTimer = null;
    const handleRealtimeInvalidation = (event) => {
      const detail = event?.detail || {};
      if (
        detail.resyncRequired === true ||
        detail.types?.includes("alert.updated")
      ) {
        // Coalesce bursts of alert events into one count request.
        if (refreshTimer !== null) window.clearTimeout(refreshTimer);
        refreshTimer = window.setTimeout(() => {
          refreshTimer = null;
          void refreshAlertCount();
        }, 300);
      }
    };
    window.addEventListener(
      "michan:realtime-invalidation",
      handleRealtimeInvalidation,
    );
    return () => {
      window.removeEventListener(
        "michan:realtime-invalidation",
        handleRealtimeInvalidation,
      );
      if (refreshTimer !== null) window.clearTimeout(refreshTimer);
    };
  }, [currentUser, refreshAlertCount]);

  const handleLogout = useCallback(async () => {
    try {
      await authService.logout();
    } catch {
      // Clear the local session even when the Backend cannot be reached.
    } finally {
      setCurrentUser(null);
      setActiveAlertCount(0);
      setScreen("dashboard");
    }
  }, []);

  const handleSessionInvalidated = useCallback(() => {
    // Used after an ADMIN changes their own role: Backend has already revoked
    // the token, so clear local UI state without sending another logout request.
    setCurrentUser(null);
    setActiveAlertCount(0);
    setScreen("dashboard");
  }, []);

  useEffect(() => {
    if (!isMockApiEnabled && !currentUser) return undefined;
    if (!isMockApiEnabled && !isAlertsSuggestionsApiEnabled) {
      return undefined;
    }

    // Defer the first read by one task. React StrictMode's development-only
    // setup/cleanup pass cancels this timer before it can reach the Backend.
    const timer = window.setTimeout(() => {
      void refreshAlertCount();
    }, 0);

    return () => {
      window.clearTimeout(timer);
      alertCountControllerRef.current?.abort();
      alertCountControllerRef.current = null;
    };
  }, [currentUser, refreshAlertCount]);

  if (!isMockApiEnabled && !currentUser) {
    return <LoginPage onAuthenticated={setCurrentUser} />;
  }

  const pages = {
    dashboard: <DashboardPage />,
    devices: <DevicesPage />,
    voice: <VoicePage />,
    alerts: <AlertsPage onAlertsChanged={refreshAlertCount} />,
    history: <HistoryPage />,
    "cmd-history": <CommandHistoryPage currentUser={currentUser} />,
    settings: <SettingsPage currentUser={currentUser} />,
    users: (
      <AdminUsersPage
        currentUser={currentUser}
        onSessionInvalidated={handleSessionInvalidated}
      />
    ),
  };

  // const integratedFeatures = [
  //   "Auth",
  //   ...(isDashboardApiEnabled ? ["Dashboard"] : []),
  //   ...(isHistoryApiEnabled ? ["Sensor History"] : []),
  //   ...(isDeviceCommandsApiEnabled
  //     ? ["Devices & Commands", "Command Log (Admin)"]
  //     : []),
  //   ...(isSettingsApiEnabled ? ["System Settings"] : []),
  //   ...(isAlertsSuggestionsApiEnabled ? ["Alerts & Suggestions"] : []),
  //   ...(isVoiceApiEnabled ? ["Voice Assistant"] : []),
  //   ...(isUsersApiEnabled ? ["User Management (Admin)"] : []),
  //   ...(isRealtimeApiEnabled ? ["Realtime WebSocket"] : []),
  // ];
  // const pendingFeatures = [
  //   ...(!isDashboardApiEnabled ? ["Dashboard"] : []),
  //   ...(!isHistoryApiEnabled ? ["Sensor History"] : []),
  //   ...(!isDeviceCommandsApiEnabled ? ["Devices control", "Command Log"] : []),
  //   ...(!isSettingsApiEnabled ? ["Settings"] : []),
  //   ...(!isAlertsSuggestionsApiEnabled ? ["Alerts & Suggestions"] : []),
  //   ...(!isVoiceApiEnabled ? ["Voice"] : []),
  //   ...(!isUsersApiEnabled ? ["User Management"] : []),
  //   ...(!isRealtimeApiEnabled ? ["Realtime WebSocket"] : []),
  // ];
  // const integrationBanner = isMockApiEnabled
  //   ? null
  //   : `${integratedFeatures.join(", ")} đang dùng Backend API. ${
  //       pendingFeatures.length
  //         ? `${pendingFeatures.join(", ")} vẫn dùng Mock hoặc chưa tích hợp.`
  //         : "Các module tích hợp đang sử dụng Backend trực tiếp."
  //     }`;

  return (
    <div className="flex h-screen overflow-hidden bg-[#080f1e]">
      <Sidebar
        active={activeScreen}
        showUserManagement={canManageUsers}
        onChange={setScreen}
        alertCount={activeAlertCount}
        footerLabel={
          isMockApiEnabled
            ? "Dữ liệu mô phỏng đang bật"
            : isAlertsSuggestionsApiEnabled
              ? "Alerts & Suggestions: Backend thật"
              : isDeviceCommandsApiEnabled
                ? "Devices & Commands: Backend thật"
                : isDashboardApiEnabled && isHistoryApiEnabled
                  ? "Dashboard + History: Backend thật · module khác: Mock"
                  : isDashboardApiEnabled
                    ? "Dashboard: Backend thật · module khác: Mock"
                    : "Đăng nhập Backend · các module Mock"
        }
      />
      <div className="flex flex-1 flex-col overflow-hidden">
        <Header
          screen={activeScreen}
          onAlert={() => setScreen("alerts")}
          currentUser={isMockApiEnabled ? null : currentUser}
          onLogout={isMockApiEnabled ? undefined : handleLogout}
          realtimeStatus={
            isMockApiEnabled || !currentUser || !isRealtimeApiEnabled
              ? "disabled"
              : realtimeStatus
          }
        />
        <main className="flex-1 overflow-y-auto">
          {/* {integrationBanner && (
            <div className="mx-6 mt-5 rounded-xl border border-amber-400/20 bg-amber-400/10 px-4 py-3 text-xs leading-5 text-amber-100">
              {integrationBanner}
            </div>
          )} */}
          {pages[activeScreen]}
        </main>
      </div>
    </div>
  );
}
