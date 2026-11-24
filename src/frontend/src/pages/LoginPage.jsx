import { useState } from "react";
import { authService } from "../services/authService";

export default function LoginPage({ onAuthenticated }) {
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [isSubmitting, setIsSubmitting] = useState(false);

  async function handleSubmit(event) {
    event.preventDefault();
    setError("");
    setIsSubmitting(true);

    try {
      const user = await authService.login({
        username: username.trim(),
        password,
      });
      onAuthenticated(user);
    } catch (loginError) {
      setError(loginError?.message || "Đăng nhập không thành công.");
    } finally {
      setIsSubmitting(false);
    }
  }

  return (
    <main className="min-h-screen bg-[#080f1e] flex items-center justify-center px-4 py-10">
      <section className="w-full max-w-md rounded-2xl border border-white/10 bg-[#0f1629] p-8 shadow-2xl shadow-black/30">
        <div className="mb-8 flex items-center gap-3">
          <div className="flex h-12 w-12 items-center justify-center rounded-xl bg-cyan-500 text-xl font-bold text-[#080f1e] shadow-lg shadow-cyan-500/20">
            M
          </div>
          <div>
            <h1 className="text-xl font-semibold text-white">Mi-chan</h1>
            <p className="mt-1 text-xs text-cyan-400">
              Nhà thông minh · Đăng nhập
            </p>
          </div>
        </div>

        <div className="mb-6">
          <h2 className="text-lg font-semibold text-white">
            Chào mừng trở lại
          </h2>
          <p className="mt-1 text-sm text-slate-400">
            Đăng nhập bằng tài khoản được cấp cho hệ thống Mi-chan.
          </p>
        </div>

        <form onSubmit={handleSubmit} className="space-y-5">
          <label className="block">
            <span className="mb-2 block text-sm font-medium text-slate-300">
              Tên đăng nhập
            </span>
            <input
              autoComplete="username"
              autoFocus
              required
              value={username}
              onChange={(event) => setUsername(event.target.value)}
              className="w-full rounded-lg border border-white/10 bg-[#080f1e] px-4 py-3 text-sm text-white outline-none transition placeholder:text-slate-600 focus:border-cyan-400"
              placeholder="Nhập username"
            />
          </label>

          <label className="block">
            <span className="mb-2 block text-sm font-medium text-slate-300">
              Mật khẩu
            </span>
            <input
              type="password"
              autoComplete="current-password"
              required
              minLength={8}
              value={password}
              onChange={(event) => setPassword(event.target.value)}
              className="w-full rounded-lg border border-white/10 bg-[#080f1e] px-4 py-3 text-sm text-white outline-none transition placeholder:text-slate-600 focus:border-cyan-400"
              placeholder="Nhập mật khẩu"
            />
          </label>

          {error && (
            <div
              role="alert"
              className="rounded-lg border border-red-400/20 bg-red-400/10 px-4 py-3 text-sm text-red-200"
            >
              {error}
            </div>
          )}

          <button
            type="submit"
            disabled={isSubmitting || !username.trim() || !password}
            className="w-full rounded-lg bg-cyan-500 px-4 py-3 text-sm font-semibold text-[#06101f] transition hover:bg-cyan-400 disabled:cursor-not-allowed disabled:opacity-50"
          >
            {isSubmitting ? "Đang đăng nhập..." : "Đăng nhập"}
          </button>
        </form>

        <p className="mt-6 text-center text-xs leading-5 text-slate-500">
          Phiên đăng nhập được giữ trong bộ nhớ trang. Khi tải lại trang, bạn
          cần đăng nhập lại.
        </p>
      </section>
    </main>
  );
}
