import { BellIcon } from "../icons/Icons";

export default function Header({ screen, onAlert, currentUser, onLogout }) {
  const titles = {
    dashboard: "Smart Home Dashboard",
    devices: "Device Control",
    voice: "Voice Assistant",
    alerts: "Alerts & Recommendations",
    history: "Sensor History",
    "cmd-history": "Command Log",
    system: "System Status",
    settings: "Settings",
    users: "Quản lý tài khoản",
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
        {currentUser && (
          <div className="hidden items-center gap-3 sm:flex">
            <div className="text-right">
              <p className="text-xs font-medium text-slate-200">{currentUser.username}</p>
              <p className="text-[10px] text-slate-500">{currentUser.role === "ADMIN" ? "Quản trị viên" : "Người dùng"}</p>
            </div>
            <button
              type="button"
              onClick={onLogout}
              className="rounded-lg border border-white/10 px-3 py-2 text-xs text-slate-300 transition hover:border-red-400/30 hover:bg-red-400/10 hover:text-red-200"
            >
              Đăng xuất
            </button>
          </div>
        )}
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
