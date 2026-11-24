import { useEffect, useMemo, useState } from "react";
import { ApiError, clearAccessToken, isMockApiEnabled, isUsersApiEnabled } from "../api/client";
import { userService } from "../services/userService";

const PAGE_SIZE = 20;
const ROLE_LABELS = {
  ADMIN: "Quản trị viên",
  HOME_USER: "Người dùng nhà",
};

function countCodePoints(value) {
  return Array.from(value).length;
}

function formatCreatedAt(value) {
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "Không rõ";
  return new Intl.DateTimeFormat("vi-VN", {
    dateStyle: "medium",
    timeStyle: "short",
  }).format(date);
}

function fieldErrorText(error) {
  if (!Array.isArray(error?.errors) || error.errors.length === 0) return "";
  const labels = { username: "Tên tài khoản", password: "Mật khẩu", role: "Vai trò" };
  return error.errors
    .map((issue) => `${labels[issue.field] || issue.field}: dữ liệu không hợp lệ (${issue.code}).`)
    .join(" ");
}

function describeUserError(error, action = "request") {
  const code = error?.code;
  if (code === "USERNAME_CONFLICT") {
    return "Tên tài khoản này đã tồn tại. Hãy chọn username khác.";
  }
  if (code === "LAST_ADMIN_CONFLICT") {
    return "Không thể hạ quyền Admin cuối cùng. Hệ thống phải luôn còn ít nhất một ADMIN.";
  }
  if (code === "VALIDATION_ERROR") {
    return fieldErrorText(error) || "Thông tin gửi lên không hợp lệ. Hãy kiểm tra lại các trường.";
  }
  if (error?.status === 401) return "Phiên đăng nhập đã hết hạn. Vui lòng đăng nhập lại.";
  if (error?.status === 403) return "Backend từ chối thao tác. Chỉ ADMIN được quản lý tài khoản.";
  if (error?.status === 404) return "Không tìm thấy tài khoản cần cập nhật. Hãy tải lại danh sách.";
  if (error?.status === 429) {
    const wait = error.retryAfter ? ` Thử lại sau ${error.retryAfter} giây.` : " Vui lòng chờ trước khi thử lại.";
    return `Backend đang giới hạn số request.${wait}`;
  }
  if (error instanceof ApiError && error.requestId) {
    return `${error.message} (request_id: ${error.requestId})`;
  }
  if (error?.message) return error.message;
  return action === "load" ? "Không thể tải danh sách tài khoản." : "Thao tác chưa hoàn tất.";
}

function RoleBadge({ role }) {
  const isAdmin = role === "ADMIN";
  return (
    <span className={`inline-flex items-center rounded-full border px-2.5 py-1 text-[11px] font-semibold ${isAdmin ? "border-violet-400/25 bg-violet-400/10 text-violet-200" : "border-cyan-400/25 bg-cyan-400/10 text-cyan-200"}`}>
      {ROLE_LABELS[role] || role}
    </span>
  );
}

function CreateUserDialog({ onClose, onCreated }) {
  const [form, setForm] = useState({ username: "", password: "", confirmPassword: "", role: "HOME_USER" });
  const [error, setError] = useState("");
  const [creating, setCreating] = useState(false);

  function updateField(field, value) {
    setForm((current) => ({ ...current, [field]: value }));
    setError("");
  }

  async function submit(event) {
    event.preventDefault();
    if (creating) return;

    const username = form.username.trim();
    const usernameLength = countCodePoints(username);
    const passwordLength = countCodePoints(form.password);

    if (usernameLength < 1 || usernameLength > 64) {
      setError("Username sau khi bỏ khoảng trắng đầu/cuối phải dài 1–64 ký tự.");
      return;
    }
    if (passwordLength < 8 || passwordLength > 128) {
      setError("Mật khẩu phải dài 8–128 ký tự. Mật khẩu được gửi nguyên văn, kể cả khoảng trắng.");
      return;
    }
    if (form.password !== form.confirmPassword) {
      setError("Mật khẩu xác nhận không khớp.");
      return;
    }

    setCreating(true);
    setError("");
    try {
      // Password is sent as entered; never trim, normalize, or persist it locally.
      const created = await userService.create({
        username,
        password: form.password,
        role: form.role,
      });
      setForm({ username: "", password: "", confirmPassword: "", role: "HOME_USER" });
      onCreated(created);
    } catch (requestError) {
      setError(describeUserError(requestError, "create"));
    } finally {
      setCreating(false);
    }
  }

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4" role="presentation" onMouseDown={(event) => { if (event.target === event.currentTarget && !creating) onClose(); }}>
      <section className="w-full max-w-lg rounded-2xl border border-white/10 bg-[#111b30] p-5 shadow-2xl" role="dialog" aria-modal="true" aria-labelledby="create-user-title">
        <div className="mb-5 flex items-start justify-between gap-4">
          <div>
            <p className="text-[11px] font-semibold uppercase tracking-[0.18em] text-cyan-400">User administration</p>
            <h2 id="create-user-title" className="mt-1 text-xl font-semibold text-white">Tạo tài khoản mới</h2>
            <p className="mt-1 text-sm text-slate-400">Backend chỉ nhận username, password và role.</p>
          </div>
          <button type="button" onClick={onClose} disabled={creating} aria-label="Đóng" className="rounded-lg px-2 py-1 text-xl text-slate-400 hover:bg-white/5 hover:text-white disabled:opacity-40">×</button>
        </div>

        <form onSubmit={submit} className="space-y-4">
          <label className="block">
            <span className="mb-1.5 block text-xs font-medium text-slate-300">Tên tài khoản</span>
            <input autoFocus required minLength={1} maxLength={128} autoComplete="off" value={form.username} onChange={(event) => updateField("username", event.target.value)} placeholder="ví dụ: home-user-02" className="w-full rounded-xl border border-white/10 bg-[#0a1324] px-3 py-2.5 text-sm text-white outline-none transition placeholder:text-slate-600 focus:border-cyan-400/60" />
            <span className="mt-1 block text-[11px] text-slate-500">1–64 ký tự sau khi bỏ khoảng trắng đầu/cuối.</span>
          </label>

          <label className="block">
            <span className="mb-1.5 block text-xs font-medium text-slate-300">Mật khẩu</span>
            <input required type="password" autoComplete="new-password" value={form.password} onChange={(event) => updateField("password", event.target.value)} placeholder="8–128 ký tự" className="w-full rounded-xl border border-white/10 bg-[#0a1324] px-3 py-2.5 text-sm text-white outline-none transition placeholder:text-slate-600 focus:border-cyan-400/60" />
            <span className="mt-1 block text-[11px] text-slate-500">Không bắt buộc tổ hợp ký tự; khoảng trắng được giữ nguyên.</span>
          </label>

          <label className="block">
            <span className="mb-1.5 block text-xs font-medium text-slate-300">Xác nhận mật khẩu</span>
            <input required type="password" autoComplete="new-password" value={form.confirmPassword} onChange={(event) => updateField("confirmPassword", event.target.value)} placeholder="Nhập lại mật khẩu" className="w-full rounded-xl border border-white/10 bg-[#0a1324] px-3 py-2.5 text-sm text-white outline-none transition placeholder:text-slate-600 focus:border-cyan-400/60" />
          </label>

          <label className="block">
            <span className="mb-1.5 block text-xs font-medium text-slate-300">Vai trò</span>
            <select value={form.role} onChange={(event) => updateField("role", event.target.value)} className="w-full rounded-xl border border-white/10 bg-[#0a1324] px-3 py-2.5 text-sm text-white outline-none focus:border-cyan-400/60">
              <option value="HOME_USER">HOME_USER – Người dùng nhà</option>
              <option value="ADMIN">ADMIN – Quản trị viên</option>
            </select>
          </label>

          {error && <div role="alert" className="rounded-xl border border-red-400/25 bg-red-400/10 px-3 py-2.5 text-sm leading-5 text-red-200">{error}</div>}

          <div className="flex flex-wrap justify-end gap-2 border-t border-white/10 pt-4">
            <button type="button" disabled={creating} onClick={onClose} className="rounded-xl border border-white/10 px-4 py-2.5 text-sm text-slate-300 transition hover:bg-white/5 disabled:opacity-50">Hủy</button>
            <button type="submit" disabled={creating} className="rounded-xl bg-cyan-500 px-4 py-2.5 text-sm font-semibold text-[#06101e] transition hover:bg-cyan-400 disabled:cursor-wait disabled:opacity-60">{creating ? "Đang tạo…" : "Tạo tài khoản"}</button>
          </div>
        </form>
      </section>
    </div>
  );
}

export default function AdminUsersPage({ currentUser, onSessionInvalidated }) {
  const isAdmin = String(currentUser?.role || "").toUpperCase() === "ADMIN";
  const [offset, setOffset] = useState(0);
  const [reloadKey, setReloadKey] = useState(0);
  const [users, setUsers] = useState([]);
  const [total, setTotal] = useState(0);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState("");
  const [notice, setNotice] = useState("");
  const [showCreate, setShowCreate] = useState(false);
  const [roleDrafts, setRoleDrafts] = useState({});
  const [updatingUserId, setUpdatingUserId] = useState(null);
  const [rowErrors, setRowErrors] = useState({});

  const pageNumber = Math.floor(offset / PAGE_SIZE) + 1;
  const pageCount = Math.max(1, Math.ceil(total / PAGE_SIZE));
  const rangeLabel = useMemo(() => {
    if (total === 0) return "Chưa có tài khoản";
    return `Hiển thị ${offset + 1}–${Math.min(offset + users.length, total)} trong ${total} tài khoản`;
  }, [offset, total, users.length]);

  useEffect(() => {
    let active = true;
    setLoading(true);
    setUsers([]);
    setLoadError("");
    userService
      .list({ limit: PAGE_SIZE, offset })
      .then((result) => {
        if (!active) return;
        setUsers(result.items);
        setTotal(result.total);
        setRoleDrafts(Object.fromEntries(result.items.map((user) => [user.user_id, user.role])));
      })
      .catch((error) => {
        if (!active) return;
        setLoadError(describeUserError(error, "load"));
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => { active = false; };
  }, [offset, reloadKey]);

  async function updateRole(user) {
    const nextRole = roleDrafts[user.user_id] || user.role;
    if (nextRole === user.role || updatingUserId) return;

    const isSelf = user.user_id === currentUser?.user_id;
    const warning = isSelf
      ? "Bạn đang thay đổi role của chính tài khoản hiện tại. Backend sẽ thu hồi phiên đăng nhập này ngay sau khi cập nhật; bạn sẽ phải đăng nhập lại. Tiếp tục?"
      : `Đổi ${user.username} từ ${user.role} sang ${nextRole}? Backend sẽ thu hồi toàn bộ phiên của tài khoản này và người dùng phải đăng nhập lại.`;
    if (!window.confirm(warning)) {
      setRoleDrafts((current) => ({ ...current, [user.user_id]: user.role }));
      return;
    }

    setUpdatingUserId(user.user_id);
    setRowErrors((current) => ({ ...current, [user.user_id]: "" }));
    setNotice("");
    try {
      const updated = await userService.changeRole(user.user_id, nextRole);
      if (isSelf && updated.role !== user.role) {
        window.alert("Role của tài khoản hiện tại đã được thay đổi. Phiên ADMIN cũ đã bị thu hồi; vui lòng đăng nhập lại.");
        clearAccessToken();
        onSessionInvalidated?.();
        return;
      }
      setNotice(`Đã cập nhật ${updated.username} thành ${ROLE_LABELS[updated.role] || updated.role}. Các phiên hiện có của tài khoản này đã bị thu hồi; người dùng cần đăng nhập lại.`);
      setReloadKey((value) => value + 1);
    } catch (error) {
      setRowErrors((current) => ({ ...current, [user.user_id]: describeUserError(error, "update") }));
      setRoleDrafts((current) => ({ ...current, [user.user_id]: user.role }));
    } finally {
      setUpdatingUserId(null);
    }
  }

  function handleCreated(created) {
    setShowCreate(false);
    setNotice(`Đã tạo tài khoản ${created.username} với role ${created.role}. Mật khẩu không được Backend trả về.`);
    // The API orders by created_at; move to the page where the newly created row is expected.
    setOffset(Math.floor(total / PAGE_SIZE) * PAGE_SIZE);
    setReloadKey((value) => value + 1);
  }

  if (isMockApiEnabled || !isUsersApiEnabled) {
    return <div className="p-6"><div className="rounded-2xl border border-amber-400/20 bg-amber-400/10 p-5 text-sm text-amber-100">User Management API chưa được bật. Kiểm tra `VITE_USE_MOCK_API=false` và `VITE_USERS_API_ENABLED=true`.</div></div>;
  }

  if (!isAdmin) {
    return <div className="p-6"><div role="alert" className="rounded-2xl border border-red-400/20 bg-red-400/10 p-5 text-sm text-red-200">Bạn không có quyền quản lý tài khoản. Chức năng này chỉ dành cho ADMIN.</div></div>;
  }

  return (
    <div className="space-y-6 p-6 text-slate-200">
      <section className="flex flex-col justify-between gap-4 xl:flex-row xl:items-end">
        <div>
          <p className="text-[11px] font-semibold uppercase tracking-[0.2em] text-cyan-400">Identity & access</p>
          <h2 className="mt-1 text-2xl font-semibold tracking-tight text-white">Quản lý tài khoản</h2>
          <p className="mt-2 max-w-3xl text-sm leading-6 text-slate-400">Tạo tài khoản và quản lý hai vai trò được Backend hỗ trợ. Chỉ ADMIN được truy cập chức năng này.</p>
        </div>
        <div className="flex flex-wrap gap-2">
          <button type="button" onClick={() => setReloadKey((value) => value + 1)} disabled={loading} className="rounded-xl border border-white/10 px-4 py-2.5 text-sm text-slate-300 transition hover:bg-white/5 disabled:opacity-50">{loading ? "Đang tải…" : "Tải lại"}</button>
          <button type="button" onClick={() => { setShowCreate(true); setNotice(""); }} className="rounded-xl bg-cyan-500 px-4 py-2.5 text-sm font-semibold text-[#06101e] transition hover:bg-cyan-400">+ Tạo tài khoản</button>
        </div>
      </section>

      <section className="grid gap-3 sm:grid-cols-3">
        <div className="rounded-2xl border border-white/8 bg-[#0f192c] p-4">
          <p className="text-xs text-slate-500">Tổng tài khoản</p>
          <p className="mt-2 text-2xl font-semibold tabular-nums text-white">{total}</p>
        </div>
        <div className="rounded-2xl border border-white/8 bg-[#0f192c] p-4">
          <p className="text-xs text-slate-500">Vai trò hệ thống</p>
          <p className="mt-2 text-lg font-semibold text-white">ADMIN / HOME_USER</p>
        </div>
        <div className="rounded-2xl border border-white/8 bg-[#0f192c] p-4">
          <p className="text-xs text-slate-500">Tài khoản hiện tại</p>
          <p className="mt-2 truncate text-lg font-semibold text-white">{currentUser?.username || "—"}</p>
          <p className="mt-0.5 text-[11px] text-violet-300">ADMIN</p>
        </div>
      </section>

      {notice && <div role="status" className="rounded-xl border border-emerald-400/25 bg-emerald-400/10 px-4 py-3 text-sm leading-5 text-emerald-200">{notice}</div>}
      {loadError && <div role="alert" className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-red-400/25 bg-red-400/10 px-4 py-3 text-sm text-red-200"><span>{loadError}</span><button type="button" onClick={() => setReloadKey((value) => value + 1)} className="rounded-lg border border-red-300/20 px-3 py-1.5 text-xs hover:bg-red-300/10">Thử lại</button></div>}

      <section className="overflow-hidden rounded-2xl border border-white/8 bg-[#0f192c]">
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-white/8 px-5 py-4">
          <div>
            <h3 className="font-semibold text-white">Danh sách người dùng</h3>
            <p className="mt-1 text-xs text-slate-500">{rangeLabel}</p>
          </div>
          <span className="rounded-lg border border-white/8 bg-white/[0.03] px-2.5 py-1 text-[11px] text-slate-400">Tối đa {PAGE_SIZE} tài khoản / trang</span>
        </div>

        <div className="overflow-x-auto">
          <table className="w-full min-w-[760px] text-left text-sm">
            <thead className="bg-white/[0.025] text-[11px] uppercase tracking-wider text-slate-500">
              <tr>
                <th className="px-5 py-3 font-medium">Tài khoản</th>
                <th className="px-5 py-3 font-medium">Vai trò hiện tại</th>
                <th className="px-5 py-3 font-medium">Ngày tạo</th>
                <th className="px-5 py-3 font-medium">Thay đổi vai trò</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-white/6">
              {loading && users.length === 0 && (
                <tr><td colSpan={4} className="px-5 py-12 text-center text-sm text-slate-500">Đang tải danh sách tài khoản…</td></tr>
              )}
              {!loading && !loadError && users.length === 0 && (
                <tr><td colSpan={4} className="px-5 py-12 text-center text-sm text-slate-500">Chưa có tài khoản nào.</td></tr>
              )}
              {users.map((user) => {
                const isSelf = user.user_id === currentUser?.user_id;
                const draftRole = roleDrafts[user.user_id] || user.role;
                const rowBusy = updatingUserId === user.user_id;
                return (
                  <tr key={user.user_id} className="align-top transition hover:bg-white/[0.025]">
                    <td className="px-5 py-4">
                      <div className="flex items-center gap-2 font-medium text-white">{user.username}{isSelf && <span className="rounded-md bg-cyan-400/10 px-1.5 py-0.5 text-[10px] font-semibold text-cyan-300">Bạn</span>}</div>
                      <p className="mt-1 max-w-[240px] truncate font-mono text-[10px] text-slate-600" title={user.user_id}>{user.user_id}</p>
                    </td>
                    <td className="px-5 py-4"><RoleBadge role={user.role} /></td>
                    <td className="px-5 py-4 text-xs text-slate-400">{formatCreatedAt(user.created_at)}</td>
                    <td className="px-5 py-4">
                      <div className="flex items-center gap-2">
                        <select aria-label={`Vai trò mới của ${user.username}`} value={draftRole} disabled={Boolean(updatingUserId)} onChange={(event) => setRoleDrafts((current) => ({ ...current, [user.user_id]: event.target.value }))} className="min-w-[170px] rounded-lg border border-white/10 bg-[#091325] px-2.5 py-2 text-xs text-slate-200 outline-none focus:border-cyan-400/60 disabled:opacity-50">
                          <option value="HOME_USER">HOME_USER</option>
                          <option value="ADMIN">ADMIN</option>
                        </select>
                        <button type="button" disabled={rowBusy || Boolean(updatingUserId) || draftRole === user.role} onClick={() => updateRole(user)} className="rounded-lg border border-cyan-400/25 px-3 py-2 text-xs font-medium text-cyan-200 transition hover:bg-cyan-400/10 disabled:cursor-not-allowed disabled:opacity-35">{rowBusy ? "Đang lưu…" : "Cập nhật"}</button>
                      </div>
                      {rowErrors[user.user_id] && <p role="alert" className="mt-2 max-w-[300px] text-xs leading-5 text-red-300">{rowErrors[user.user_id]}</p>}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>

        <div className="flex flex-wrap items-center justify-between gap-3 border-t border-white/8 px-5 py-4">
          <p className="text-xs text-slate-500">{rangeLabel}</p>
          <div className="flex items-center gap-2">
            <button type="button" disabled={offset === 0 || loading} onClick={() => setOffset((value) => Math.max(0, value - PAGE_SIZE))} className="rounded-lg border border-white/10 px-3 py-2 text-xs text-slate-300 transition hover:bg-white/5 disabled:opacity-35">Trước</button>
            <span className="min-w-[92px] text-center text-xs tabular-nums text-slate-400">Trang {pageNumber} / {pageCount}</span>
            <button type="button" disabled={offset + PAGE_SIZE >= total || loading} onClick={() => setOffset((value) => value + PAGE_SIZE)} className="rounded-lg border border-white/10 px-3 py-2 text-xs text-slate-300 transition hover:bg-white/5 disabled:opacity-35">Tiếp</button>
          </div>
        </div>
      </section>

      <div className="rounded-xl border border-amber-400/15 bg-amber-400/[0.06] px-4 py-3 text-xs leading-5 text-amber-100/80">
        Đổi role sẽ thu hồi toàn bộ phiên đăng nhập hiện có của tài khoản được thay đổi. Người dùng đó cần đăng nhập lại. Backend luôn bảo vệ ADMIN cuối cùng; không có chức năng public signup, xóa tài khoản hoặc đặt lại mật khẩu trong API contract hiện tại.
      </div>

      {showCreate && <CreateUserDialog onClose={() => setShowCreate(false)} onCreated={handleCreated} />}
    </div>
  );
}
