export default function DeviceBadge({ name, state, icon }) {
  const isActive = state === 'on' || state === 'open' || state === 'alert'
  const label = { on: 'ON', off: 'OFF', open: 'OPEN', closed: 'CLOSED', alert: 'ALERT', normal: 'NORMAL' }[state]
  const color = isActive ? 'text-cyan-400 border-cyan-500/30 bg-cyan-500/10' : 'text-slate-400 border-white/10 bg-white/5'
  return (
    <div className={`flex items-center justify-between rounded-xl border px-4 py-3 ${color}`}>
      <div className="flex items-center gap-3">
        <span className="w-5 h-5">{icon}</span>
        <span className="text-sm font-medium">{name}</span>
      </div>
      <span className={`text-xs font-bold mono ${isActive ? 'text-cyan-400' : 'text-slate-500'}`}>{label}</span>
    </div>
  )
}
