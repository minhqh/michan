import { useCallback, useEffect, useState } from "react";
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
import {
  isAlertsSuggestionsApiEnabled,
  isDashboardApiEnabled,
  isDeviceCommandsApiEnabled,
  isHistoryApiEnabled,
  isMockApiEnabled,
  isSettingsApiEnabled,
  isUsersApiEnabled,
  isVoiceApiEnabled,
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
  const canManageUsers = !isMockApiEnabled && isUsersApiEnabled && String(currentUser?.role || "").toUpperCase() === "ADMIN";
  const activeScreen = screen === "users" && !canManageUsers ? "dashboard" : screen;

  useEffect(() => {
    if (isMockApiEnabled) return undefined;

    const handleSessionExpired = () => setCurrentUser(null);
    window.addEventListener("michan:auth-expired", handleSessionExpired);
    return () =>
      window.removeEventListener("michan:auth-expired", handleSessionExpired);
  }, []);

  const refreshAlertCount = useCallback(async () => {
    if (!isMockApiEnabled && !isAlertsSuggestionsApiEnabled) {
      setActiveAlertCount(0);
      return;
    }

    try {
      const result = await alertService.getAlerts({
        status: "ACTIVE",
        limit: 1,
        offset: 0,
      });
      const total = getActiveAlertTotal(result);
      if (total !== null) setActiveAlertCount(total);
    } catch {
      // Keep the last known count while the Backend is temporarily unavailable.
    }
  }, []);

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

    let isCurrent = true;
    alertService
      .getAlerts({ status: "ACTIVE", limit: 1, offset: 0 })
      .then((result) => {
        if (!isCurrent) return;
        const total = getActiveAlertTotal(result);
        if (total !== null) setActiveAlertCount(total);
      })
      .catch(() => {
        // Keep the last known count if alerts are temporarily unavailable.
      });

    return () => {
      isCurrent = false;
    };
  }, [screen, currentUser]);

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
    users: <AdminUsersPage currentUser={currentUser} onSessionInvalidated={handleSessionInvalidated} />,
  };

  const integratedFeatures = [
    "Auth",
    ...(isDashboardApiEnabled ? ["Dashboard"] : []),
    ...(isHistoryApiEnabled ? ["Sensor History"] : []),
    ...(isDeviceCommandsApiEnabled
      ? ["Devices & Commands", "Command Log (Admin)"]
      : []),
    ...(isSettingsApiEnabled ? ["System Settings"] : []),
    ...(isAlertsSuggestionsApiEnabled ? ["Alerts & Suggestions"] : []),
    ...(isVoiceApiEnabled ? ["Voice Assistant"] : []),
    ...(isUsersApiEnabled ? ["User Management (Admin)"] : []),
  ];
  const pendingFeatures = [
    ...(!isDashboardApiEnabled ? ["Dashboard"] : []),
    ...(!isHistoryApiEnabled ? ["Sensor History"] : []),
    ...(!isDeviceCommandsApiEnabled
      ? ["Devices control", "Command Log"]
      : []),
    ...(!isSettingsApiEnabled ? ["Settings"] : []),
    ...(!isAlertsSuggestionsApiEnabled ? ["Alerts & Suggestions"] : []),
    ...(!isVoiceApiEnabled ? ["Voice"] : []),
    ...(!isUsersApiEnabled ? ["User Management"] : []),
  ];
  const integrationBanner = isMockApiEnabled
    ? null
    : `${integratedFeatures.join(", ")} đang dùng Backend HTTP API v1.0.0. ${pendingFeatures.join(", ")} vẫn dùng Mock hoặc chưa tích hợp.`;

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
        />
        <main className="flex-1 overflow-y-auto">
          {integrationBanner && (
            <div className="mx-6 mt-5 rounded-xl border border-amber-400/20 bg-amber-400/10 px-4 py-3 text-xs leading-5 text-amber-100">
              {integrationBanner}
            </div>
          )}
          {pages[activeScreen]}
        </main>
      </div>
    </div>
  );
}
