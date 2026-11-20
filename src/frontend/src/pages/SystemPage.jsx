import { systemNodes } from "../data/mockData";

export default function SystemPage() {
  return (
    <div className="p-6 space-y-6 max-w-3xl">
      {/* Connection flow */}
      <div className="rounded-2xl bg-[#162040] border border-white/5 p-6">
        <h3 className="text-sm font-semibold text-white mb-6">
          System Architecture Flow
        </h3>
        <div className="flex items-center gap-0 flex-wrap">
          {systemNodes.map((node, i) => (
            <div key={i} className="flex items-center">
              <div
                className={`rounded-xl border p-4 min-w-[120px] text-center ${
                  node.status === "online"
                    ? "border-green-500/30 bg-green-500/5"
                    : node.status === "warning"
                      ? "border-yellow-500/30 bg-yellow-500/5"
                      : "border-red-500/30 bg-red-500/5"
                }`}
              >
                <div
                  className={`w-2 h-2 rounded-full mx-auto mb-2 ${
                    node.status === "online"
                      ? "bg-green-400"
                      : node.status === "warning"
                        ? "bg-yellow-400 blink"
                        : "bg-red-400"
                  }`}
                ></div>
                <p className="text-xs font-medium text-white">{node.label}</p>
                {node.latency !== "—" && (
                  <p className="text-[10px] mono text-slate-500 mt-1">
                    {node.latency}
                  </p>
                )}
              </div>
              {i < systemNodes.length - 1 && (
                <div className="w-6 h-px bg-gradient-to-r from-green-500/40 to-green-500/20 mx-1"></div>
              )}
            </div>
          ))}
        </div>
      </div>

      {/* Status list */}
      <div className="rounded-2xl bg-[#162040] border border-white/5 overflow-hidden">
        {systemNodes.map((node, i) => (
          <div
            key={i}
            className="flex items-center justify-between px-5 py-3.5 border-b border-white/5 last:border-0"
          >
            <div className="flex items-center gap-3">
              <span
                className={`w-2 h-2 rounded-full ${
                  node.status === "online"
                    ? "bg-green-400"
                    : node.status === "warning"
                      ? "bg-yellow-400 blink"
                      : "bg-red-400"
                }`}
              ></span>
              <span className="text-sm text-slate-200">{node.label}</span>
            </div>
            <div className="flex items-center gap-4">
              {node.latency !== "—" && (
                <span className="mono text-[11px] text-slate-500">
                  Latency: {node.latency}
                </span>
              )}
              <span
                className={`text-[10px] font-bold px-2 py-0.5 rounded-full capitalize ${
                  node.status === "online"
                    ? "bg-green-500/20 text-green-400"
                    : node.status === "warning"
                      ? "bg-yellow-500/20 text-yellow-400"
                      : "bg-red-500/20 text-red-400"
                }`}
              >
                {node.status}
              </span>
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}
