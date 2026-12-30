import { FormEvent, useState } from "react";
import { Activity, Bot, Database, LogOut, ShieldCheck, Sparkles } from "lucide-react";
import {
  AuthUser,
  clearAuthSession,
  getStoredUser,
  loginApi,
} from "./api/client";
import AgentsPage from "./pages/AgentsPage";
import DataPage from "./pages/DataPage";
import HarnessPage from "./pages/HarnessPage";
import MonitorPage from "./pages/MonitorPage";

type NavKey = "data" | "harness" | "agents" | "monitor";

export default function App() {
  const [user, setUser] = useState<AuthUser | null>(() => getStoredUser());
  const [nav, setNav] = useState<NavKey>("data");
  const [username, setUsername] = useState("admin");
  const [password, setPassword] = useState("change_me_admin_123");
  const [loginErr, setLoginErr] = useState("");
  const [loading, setLoading] = useState(false);

  const handleLogin = async (e: FormEvent) => {
    e.preventDefault();
    try {
      setLoading(true);
      setLoginErr("");
      const res = await loginApi(username, password);
      setUser(res.user);
    } catch (err) {
      setLoginErr(err instanceof Error ? err.message : "登录失败");
    } finally {
      setLoading(false);
    }
  };

  const handleLogout = () => {
    clearAuthSession();
    setUser(null);
  };

  if (!user) {
    return (
      <div className="min-h-screen flex items-center justify-center bg-gradient-to-br from-slate-900 via-slate-800 to-brand-900 p-4">
        <form
          onSubmit={handleLogin}
          className="w-full max-w-md bg-white rounded-2xl shadow-xl p-8 space-y-5"
        >
          <div className="flex items-center gap-2.5">
            <div className="w-10 h-10 rounded-xl bg-brand-600 text-white flex items-center justify-center">
              <Sparkles className="w-5 h-5" />
            </div>
            <div>
              <h1 className="text-xl font-bold text-slate-900">SheFitOps</h1>
              <p className="text-xs text-slate-500">欧美跨境女装 AI 运营闭环工作台</p>
            </div>
          </div>

          {loginErr && (
            <div className="p-2.5 rounded-lg bg-red-50 border border-red-200 text-red-700 text-xs">
              {loginErr}
            </div>
          )}

          <div className="space-y-3">
            <div>
              <label className="block text-xs font-medium text-slate-600 mb-1">账号</label>
              <input
                value={username}
                onChange={(e) => setUsername(e.target.value)}
                className="w-full border rounded-lg px-3 py-2 text-sm"
                required
              />
            </div>
            <div>
              <label className="block text-xs font-medium text-slate-600 mb-1">密码</label>
              <input
                type="password"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                className="w-full border rounded-lg px-3 py-2 text-sm"
                required
              />
            </div>
          </div>

          <button
            type="submit"
            disabled={loading}
            className="w-full py-2.5 rounded-lg bg-brand-600 text-white text-sm font-semibold hover:bg-brand-700 disabled:opacity-50"
          >
            {loading ? "登录中..." : "登录工作台"}
          </button>

          <p className="text-xs text-slate-400 text-center">
            演示账号：admin（全店写权限） / operator（仅 shopify_us 只读+发起）
          </p>
        </form>
      </div>
    );
  }

  const navItems: Array<{ key: NavKey; label: string; icon: typeof Database }> = [
    { key: "data", label: "01 数据层 (/data)", icon: Database },
    { key: "harness", label: "02 Harness (/harness)", icon: ShieldCheck },
    { key: "agents", label: "03 Agent (/agents)", icon: Bot },
    { key: "monitor", label: "监控与评测 (/monitor)", icon: Activity },
  ];

  return (
    <div className="min-h-screen flex bg-slate-50">
      <aside className="w-64 bg-slate-900 text-slate-100 flex flex-col justify-between p-4 shrink-0">
        <div className="space-y-6">
          <div className="flex items-center gap-2.5 px-2">
            <div className="w-8 h-8 rounded-lg bg-brand-600 flex items-center justify-center">
              <Sparkles className="w-4 h-4 text-white" />
            </div>
            <div>
              <div className="font-bold text-sm">SheFitOps</div>
              <div className="text-[11px] text-slate-400">v1.0 AI Ops Console</div>
            </div>
          </div>

          <nav className="space-y-1">
            {navItems.map((item) => {
              const Icon = item.icon;
              const active = nav === item.key;
              return (
                <button
                  key={item.key}
                  onClick={() => setNav(item.key)}
                  className={`w-full flex items-center gap-2.5 px-3 py-2.5 rounded-lg text-sm font-medium transition ${
                    active
                      ? "bg-brand-600 text-white"
                      : "text-slate-300 hover:bg-slate-800 hover:text-white"
                  }`}
                >
                  <Icon className="w-4 h-4" />
                  {item.label}
                </button>
              );
            })}
          </nav>
        </div>

        <div className="border-t border-slate-800 pt-4 space-y-2">
          <div className="px-2 text-xs">
            <div className="font-semibold text-white">{user.username}</div>
            <div className="text-slate-400">
              角色：{user.role} · 店铺：{JSON.stringify(user.allowed_store_ids)}
            </div>
          </div>
          <button
            onClick={handleLogout}
            className="w-full flex items-center gap-2 px-3 py-2 rounded-lg text-xs text-slate-300 hover:bg-slate-800"
          >
            <LogOut className="w-3.5 h-3.5" />
            退出登录
          </button>
        </div>
      </aside>

      <main className="flex-1 p-6 overflow-y-auto max-w-7xl mx-auto w-full">
        {nav === "data" && <DataPage />}
        {nav === "harness" && <HarnessPage user={user} />}
        {nav === "agents" && <AgentsPage user={user} />}
        {nav === "monitor" && <MonitorPage user={user} />}
      </main>
    </div>
  );
}
