import {
  BellIcon,
  ChartIcon,
  ChipIcon,
  CogIcon,
  GridIcon,
  ListIcon,
  MicIcon,
  UsersIcon,
  // ServerIcon,
} from "../icons/Icons";

const navItems = [
  { id: "dashboard", label: "Dashboard", icon: <GridIcon /> },
  { id: "devices", label: "Devices", icon: <ChipIcon /> },
  { id: "voice", label: "Voice Assistant", icon: <MicIcon /> },
  { id: "alerts", label: "Alerts", icon: <BellIcon /> },
  { id: "history", label: "Sensor History", icon: <ChartIcon /> },
  { id: "cmd-history", label: "Command Log", icon: <ListIcon /> },
  {
    id: "users",
    label: "User Management",
    icon: <UsersIcon />,
    adminOnly: true,
  },
  // { id: "system", label: "System Status", icon: <ServerIcon /> },
  { id: "settings", label: "Settings", icon: <CogIcon /> },
];

export default function Sidebar({
  active,
  onChange,
  alertCount = 0,
  // footerLabel = "Chưa có dữ liệu kết nối",
  showUserManagement = false,
}) {
  const visibleNavItems = navItems.filter(
    (item) => !item.adminOnly || showUserManagement,
  );

  return (
    <aside className="flex flex-col h-screen w-60 shrink-0 bg-[#0f1629] border-r border-white/5">
      {/* Logo */}
      <div className="flex items-center gap-3 px-5 py-5 border-b border-white/5">
        <div className="w-9 h-9 rounded-xl bg-cyan-500 flex items-center justify-center text-navy-900 font-bold text-lg shadow-lg shadow-cyan-500/30">
          M
        </div>
        <div>
          <div className="font-semibold text-white text-sm leading-none">
            Mi-chan
          </div>
          <div className="text-[10px] text-cyan-400 mt-0.5 leading-none">
            Nhà thông minh
          </div>
        </div>
      </div>

      {/* Nav */}
      <nav className="flex-1 overflow-y-auto py-4 px-3 space-y-0.5">
        {visibleNavItems.map((item) => (
          <button
            key={item.id}
            onClick={() => onChange(item.id)}
            className={`w-full flex items-center gap-3 px-3 py-2.5 rounded-lg text-sm font-medium transition-all duration-150 text-left group
              ${
                active === item.id
                  ? "bg-cyan-500/15 text-cyan-400 shadow-sm"
                  : "text-slate-400 hover:text-slate-200 hover:bg-white/5"
              }`}
          >
            <span
              className={`w-4 h-4 shrink-0 ${active === item.id ? "text-cyan-400" : "text-slate-500 group-hover:text-slate-300"}`}
            >
              {item.icon}
            </span>
            {item.label}
            {item.id === "alerts" && alertCount > 0 && (
              <span className="ml-auto min-w-4 h-4 px-1 bg-red-500 text-white text-[10px] font-bold rounded-full flex items-center justify-center">
                {alertCount > 99 ? "99+" : alertCount}
              </span>
            )}
          </button>
        ))}
      </nav>

      {/* Connection is not inferred from the fact that the UI/API can be loaded. */}
      {/* <div className="px-4 py-4 border-t border-white/5">
        <div className="flex items-center gap-2 text-xs text-slate-400">
          <span className="h-2 w-2 rounded-full bg-slate-500"></span>
          <span>{footerLabel}</span>
        </div>
      </div> */}
    </aside>
  );
}
