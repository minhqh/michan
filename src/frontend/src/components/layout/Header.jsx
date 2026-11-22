import { BellIcon } from "../icons/Icons";

export default function Header({ screen, onAlert }) {
  const titles = {
    dashboard: "Smart Home Dashboard",
    devices: "Device Control",
    voice: "Voice Assistant",
    alerts: "Alerts & Recommendations",
    history: "Sensor History",
    "cmd-history": "Command Log",
    system: "System Status",
    settings: "Settings",
  };
  const now = new Date().toLocaleString("vi-VN", {
    dateStyle: "medium",
    timeStyle: "short",
  });
  return (
    <header className="flex items-center justify-between px-6 py-3.5 border-b border-white/5 bg-[#0f1629]/80 backdrop-blur-sm sticky top-0 z-20">
      <h1 className="text-base font-semibold text-white">{titles[screen]}</h1>
      <div className="flex items-center gap-4">
        <span className="text-xs text-slate-400 mono">{now}</span>
        <button
          onClick={onAlert}
          className="relative w-8 h-8 flex items-center justify-center rounded-lg hover:bg-white/5 text-slate-400 hover:text-white transition"
        >
          <BellIcon />
          <span className="absolute top-1 right-1 w-1.5 h-1.5 rounded-full bg-red-500"></span>
        </button>
        {/* <div className="flex items-center gap-2">
          <div className="w-7 h-7 rounded-full bg-gradient-to-br from-cyan-400 to-blue-600 flex items-center justify-center text-xs font-bold text-white">T</div>
          <span className="text-sm text-slate-300">Tuấn</span>
        </div> */}
      </div>
    </header>
  );
}
