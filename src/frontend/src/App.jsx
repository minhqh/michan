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
import { alertService } from "./services/alertService";
import LoginPage from "./pages/LoginPage";
import { authService } from "./services/authService";
import {
  isDashboardApiEnabled,
  isDeviceCommandsApiEnabled,
  isHistoryApiEnabled,
  isMockApiEnabled,
} from "./api/client";

export default function App() {
  const [screen, setScreen] = useState("dashboard");
  const [activeAlertCount, setActiveAlertCount] = useState(0);
  const [currentUser, setCurrentUser] = useState(null);

  useEffect(() => {
    if (isMockApiEnabled) return undefined;

    const handleSessionExpired = () => setCurrentUser(null);
    window.addEventListener("michan:auth-expired", handleSessionExpired);
    return () =>
      window.removeEventListener("michan:auth-expired", handleSessionExpired);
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

  const refreshAlertCount = useCallback(() => {
    if (!isMockApiEnabled && isDashboardApiEnabled) {
      // Alerts are not integrated in this phase; do not show a Mock badge as
      // though it were the live Backend alert count.
      setActiveAlertCount(0);
      return;
    }

    alertService
      .getAll({ status: "active" })
      .then((result) => {
        const data = Array.isArray(result?.data)
          ? result.data
          : result?.data?.alerts;
        if (result?.success !== false && Array.isArray(data)) {
          setActiveAlertCount(data.length);
        }
      })
      .catch(() => {
        // Keep the last known badge count if the alert API is temporarily unavailable.
      });
  }, []);

  useEffect(() => {
    if (!isMockApiEnabled && !currentUser) return undefined;
    if (!isMockApiEnabled && isDashboardApiEnabled) {
      return undefined;
    }

    let isCurrent = true;
    alertService
      .getAll({ status: "active" })
      .then((result) => {
        if (!isCurrent) return;
        const data = Array.isArray(result?.data)
          ? result.data
          : result?.data?.alerts;
        if (result?.success !== false && Array.isArray(data)) {
          setActiveAlertCount(data.length);
        }
      })
      .catch(() => {
        // Keep the last known badge count if the alert API is temporarily unavailable.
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
    settings: <SettingsPage />,
  };

  const integratedFeatures = [
    "Auth",
    ...(isDashboardApiEnabled ? ["Dashboard"] : []),
    ...(isHistoryApiEnabled ? ["Sensor History"] : []),
    ...(isDeviceCommandsApiEnabled ? ["Devices & Commands", "Command Log (Admin)"] : []),
  ];
  const pendingFeatures = [
    ...(!isDashboardApiEnabled ? ["Dashboard"] : []),
    ...(!isHistoryApiEnabled ? ["Sensor History"] : []),
    ...(!isDeviceCommandsApiEnabled ? ["Devices control", "Command Log"] : []),
    "Voice",
    "Alerts",
    "Settings",
  ];
  const integrationBanner = isMockApiEnabled
    ? null
    : `${integratedFeatures.join(", ")} đang dùng Backend HTTP API v1.0.0. ${pendingFeatures.join(", ")} vẫn dùng Mock hoặc chưa tích hợp.`;

  return (
    <div className="flex h-screen overflow-hidden bg-[#080f1e]">
      <Sidebar
        active={screen}
        onChange={setScreen}
        alertCount={activeAlertCount}
        footerLabel={
          isMockApiEnabled
            ? "Dữ liệu mô phỏng đang bật"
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
          screen={screen}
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
          {pages[screen]}
        </main>
      </div>
    </div>
  );
}
