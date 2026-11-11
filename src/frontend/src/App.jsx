import { useCallback, useEffect, useState } from "react";
import Sidebar from "./components/layout/Sidebar";
import Header from "./components/layout/Header";
import DashboardPage from "./pages/DashboardPage";
import DevicesPage from "./pages/DevicesPage";
import VoicePage from "./pages/VoicePage";
import AlertsPage from "./pages/AlertsPage";
import HistoryPage from "./pages/HistoryPage";
import CommandHistoryPage from "./pages/CommandHistoryPage";
// import SystemPage from "./pages/SystemPage";
import SettingsPage from "./pages/SettingsPage";
import { alertService } from "./services/alertService";

export default function App() {
  const [screen, setScreen] = useState("dashboard");
  const [activeAlertCount, setActiveAlertCount] = useState(0);

  const refreshAlertCount = useCallback(() => {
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
  }, [screen]);

  const pages = {
    dashboard: <DashboardPage />,
    devices: <DevicesPage />,
    voice: <VoicePage />,
    alerts: <AlertsPage onAlertsChanged={refreshAlertCount} />,
    history: <HistoryPage />,
    "cmd-history": <CommandHistoryPage />,
    // system: <SystemPage />,
    settings: <SettingsPage />,
  };

  return (
    <div className="flex h-screen overflow-hidden bg-[#080f1e]">
      <Sidebar
        active={screen}
        onChange={setScreen}
        alertCount={activeAlertCount}
      />
      <div className="flex-1 flex flex-col overflow-hidden">
        <Header screen={screen} onAlert={() => setScreen("alerts")} />
        <main className="flex-1 overflow-y-auto">{pages[screen]}</main>
      </div>
    </div>
  );
}
