export default function EnvCard({ label, value, unit, icon, status, updated, color }) {
  return (
    <div className="rounded-2xl bg-[#162040] border border-white/5 p-5 flex flex-col gap-3 relative overflow-hidden">
      <div className={`absolute top-0 right-0 w-24 h-24 rounded-full ${color} opacity-10 -translate-y-6 translate-x-6`}></div>
      <div className="flex items-center justify-between">
        <span className="text-xs font-medium text-slate-400 uppercase tracking-wider">{label}</span>
        <span className={`w-8 h-8 rounded-lg flex items-center justify-center ${color} bg-opacity-20`}>
          {icon}
        </span>
      </div>
      <div className="flex items-end gap-1">
        <span className="text-3xl font-bold text-white">{value}</span>
        <span className="text-base text-slate-400 mb-1">{unit}</span>
      </div>
      <div className="flex items-center justify-between">
        <span className="text-xs text-green-400 flex items-center gap-1">
          <span className="w-1.5 h-1.5 rounded-full bg-green-400 inline-block"></span>
          {status}
        </span>
        <span className="text-[10px] text-slate-500 mono">{updated}</span>
      </div>
    </div>
  )
}
