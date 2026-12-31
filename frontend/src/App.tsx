import { FormEvent, useState } from "react";
import {
  Activity,
  BookOpen,
  Home,
  LogOut,
  MessageSquare,
  Package,
  PanelLeftClose,
  PanelLeftOpen,
  Sparkles,
  Wand2,
} from "lucide-react";
import {
  AuthUser,
  clearAuthSession,
  getStoredUser,
  loginApi,
} from "./api/client";
import AgentsPage from "./pages/AgentsPage";
import ChatPage from "./pages/ChatPage";
import DataPage from "./pages/DataPage";
import HarnessPage from "./pages/HarnessPage";
import HomePage from "./pages/HomePage";
import MonitorPage from "./pages/MonitorPage";

export type NavKey = "home" | "chat" | "data" | "agents" | "harness" | "monitor";

export interface PendingLaunch {
  skuCode: string;
  mode: "new_launch" | "patrol_partial";
  goalText: string;
  nonce: number;
}

export interface PendingChat {
  skuCode: string;
  initialPrompt: string;
  autoSend?: boolean;
  nonce: number;
}

export default function App() {
  const [user, setUser] = useState<AuthUser | null>(() => getStoredUser());
  const [nav, setNav] = useState<NavKey>("home");
  const [sidebarCollapsed, setSidebarCollapsed] = useState(false);
  const [pendingLaunch, setPendingLaunch] = useState<PendingLaunch | null>(null);
  const [pendingChat, setPendingChat] = useState<PendingChat | null>(null);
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
      setNav("home");
    } catch (err) {
      setLoginErr(err instanceof Error ? err.message : "账号或密码不正确");
    } finally {
      setLoading(false);
    }
  };

  const handleLogout = () => {
    clearAuthSession();
    setUser(null);
  };

  const handleLaunchFromHome = (payload: {
    skuCode: string;
    mode: "new_launch" | "patrol_partial";
    goalText: string;
  }) => {
    setPendingLaunch({ ...payload, nonce: Date.now() });
    setNav("agents");
  };

  const handleOpenChat = (payload: {
    skuCode: string;
    initialPrompt: string;
    autoSend?: boolean;
  }) => {
    setPendingChat({ ...payload, nonce: Date.now() });
    setNav("chat");
  };

  if (!user) {
    return (
      <div className="min-h-screen flex items-center justify-center bg-gradient-to-br from-violet-50 via-white to-fuchsia-50 p-4">
        <form
          onSubmit={handleLogin}
          className="w-full max-w-md bg-white rounded-3xl shadow-xl shadow-violet-100/70 border border-slate-100 p-8 space-y-6"
        >
          <div className="flex items-center gap-3">
            <div className="w-11 h-11 rounded-2xl bg-gradient-to-br from-violet-600 to-fuchsia-600 text-white flex items-center justify-center shadow-md shadow-violet-200">
              <Sparkles className="w-5 h-5" />
            </div>
            <div>
              <h1 className="text-xl font-bold text-slate-900">SheFitOps AI</h1>
              <p className="text-xs text-slate-500">欧美跨境女装 AI 运营工作台</p>
            </div>
          </div>

          {loginErr && (
            <div className="p-3 rounded-xl bg-rose-50 border border-rose-200 text-rose-700 text-xs">
              {loginErr}
            </div>
          )}

          <div className="space-y-4">
            <div>
              <label className="block text-xs font-medium text-slate-600 mb-1.5">账号</label>
              <input
                value={username}
                onChange={(e) => setUsername(e.target.value)}
                className="w-full border border-slate-200 rounded-xl px-3.5 py-2.5 text-sm focus:outline-none focus:border-violet-400 focus:ring-4 focus:ring-violet-50"
                required
              />
            </div>
            <div>
              <label className="block text-xs font-medium text-slate-600 mb-1.5">密码</label>
              <input
                type="password"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                className="w-full border border-slate-200 rounded-xl px-3.5 py-2.5 text-sm focus:outline-none focus:border-violet-400 focus:ring-4 focus:ring-violet-50"
                required
              />
            </div>
          </div>

          <button
            type="submit"
            disabled={loading}
            className="w-full py-2.5 rounded-xl bg-gradient-to-r from-violet-600 to-fuchsia-600 text-white text-sm font-semibold hover:opacity-95 shadow-md shadow-violet-200 disabled:opacity-50 transition"
          >
            {loading ? "登录中..." : "进入工作台"}
          </button>

          <div className="pt-2 border-t border-slate-100 text-[11px] text-slate-400 text-center space-y-0.5">
            <div>店长体验号：admin / change_me_admin_123（全店管理 + 审批）</div>
            <div>运营体验号：operator / change_me_operator_123（仅独立站视角）</div>
          </div>
        </form>
      </div>
    );
  }

  const navGroups: Array<{
    group: string;
    items: Array<{ key: NavKey; label: string; icon: typeof Home }>;
  }> = [
    {
      group: "AI 创作与执行",
      items: [
        { key: "home", label: "工作台首页", icon: Home },
        { key: "chat", label: "AI 对话与生图", icon: MessageSquare },
        { key: "agents", label: "AI 方案与审批", icon: Wand2 },
      ],
    },
    {
      group: "业务资产",
      items: [
        { key: "data", label: "商品与经营数据", icon: Package },
        { key: "harness", label: "品牌合规与知识", icon: BookOpen },
      ],
    },
    {
      group: "自动看店",
      items: [{ key: "monitor", label: "巡检预警与复盘", icon: Activity }],
    },
  ];

  return (
    <div className="h-screen overflow-hidden flex bg-[#fafafd] text-slate-900">
      {/* Fixed, Collapsible Light Sidebar (does NOT scroll with main content) */}
      <aside
        className={`${
          sidebarCollapsed ? "w-[72px] px-2.5" : "w-56 px-4"
        } h-full bg-white border-r border-slate-200/80 flex flex-col justify-between py-4 shrink-0 transition-all duration-200`}
      >
        <div className="space-y-5 overflow-y-auto overflow-x-hidden">
          <div className="flex items-center justify-between gap-1 px-1">
            <button
              onClick={() => setNav("home")}
              title="SheFitOps AI 首页"
              className="flex items-center gap-2.5 text-left min-w-0"
            >
              <div className="w-8 h-8 rounded-xl bg-gradient-to-br from-violet-600 to-fuchsia-600 flex items-center justify-center shadow-sm shrink-0">
                <Sparkles className="w-4 h-4 text-white" />
              </div>
              {!sidebarCollapsed && (
                <div className="font-bold text-base tracking-tight text-slate-900 truncate">
                  SheFitOps <span className="text-violet-600 text-xs align-top">AI</span>
                </div>
              )}
            </button>

            <button
              onClick={() => setSidebarCollapsed((v) => !v)}
              title={sidebarCollapsed ? "展开导航栏" : "收起导航栏"}
              aria-label={sidebarCollapsed ? "展开导航栏" : "收起导航栏"}
              className="p-1.5 rounded-lg text-slate-400 hover:bg-slate-100 hover:text-slate-700 shrink-0 transition"
            >
              {sidebarCollapsed ? (
                <PanelLeftOpen className="w-4 h-4" />
              ) : (
                <PanelLeftClose className="w-4 h-4" />
              )}
            </button>
          </div>

          <nav className="space-y-4">
            {navGroups.map((grp) => (
              <div key={grp.group} className="space-y-1">
                {!sidebarCollapsed && (
                  <div className="px-2.5 text-[11px] font-medium text-slate-400">{grp.group}</div>
                )}
                {grp.items.map((item) => {
                  const Icon = item.icon;
                  const active = nav === item.key;
                  return (
                    <button
                      key={item.key}
                      onClick={() => setNav(item.key)}
                      title={item.label}
                      className={`w-full flex items-center ${
                        sidebarCollapsed ? "justify-center px-0" : "gap-2.5 px-3"
                      } py-2 rounded-xl text-sm font-medium transition ${
                        active
                          ? "bg-violet-50 text-violet-700"
                          : "text-slate-600 hover:bg-slate-50 hover:text-slate-900"
                      }`}
                    >
                      <Icon
                        className={`w-4 h-4 shrink-0 ${active ? "text-violet-600" : "text-slate-400"}`}
                      />
                      {!sidebarCollapsed && <span className="truncate">{item.label}</span>}
                    </button>
                  );
                })}
              </div>
            ))}
          </nav>
        </div>

        <div className="border-t border-slate-100 pt-3 space-y-2 shrink-0">
          <div
            className={`flex items-center ${
              sidebarCollapsed ? "justify-center" : "gap-2.5 px-2"
            }`}
            title={`${user.username} (${user.role === "admin" ? "店长" : "运营"})`}
          >
            <div className="w-8 h-8 rounded-full bg-violet-100 text-violet-700 font-bold text-xs flex items-center justify-center shrink-0">
              {user.username.slice(0, 1).toUpperCase()}
            </div>
            {!sidebarCollapsed && (
              <div className="min-w-0">
                <div className="font-semibold text-xs text-slate-800 truncate">{user.username}</div>
                <div className="text-[11px] text-slate-400">
                  {user.role === "admin" ? "店长 · 全店权限" : "运营 · 独立站"}
                </div>
              </div>
            )}
          </div>
          <button
            onClick={handleLogout}
            title="退出登录"
            className={`w-full flex items-center ${
              sidebarCollapsed ? "justify-center px-0" : "gap-2 px-3"
            } py-1.5 rounded-lg text-xs text-slate-500 hover:bg-slate-50 hover:text-slate-800`}
          >
            <LogOut className="w-3.5 h-3.5 shrink-0" />
            {!sidebarCollapsed && <span>退出登录</span>}
          </button>
        </div>
      </aside>

      <main className="flex-1 h-full p-5 md:p-7 overflow-y-auto">
        {nav === "home" && (
          <HomePage
            onLaunchTask={handleLaunchFromHome}
            onOpenChat={handleOpenChat}
            onNavigate={setNav}
          />
        )}
        {nav === "chat" && (
          <ChatPage
            pendingChat={pendingChat}
            onLaunchFullPlan={handleLaunchFromHome}
          />
        )}
        {nav === "data" && (
          <DataPage
            onDiagnoseSku={(skuCode) =>
              handleLaunchFromHome({
                skuCode,
                mode: "new_launch",
                goalText: `全面诊断 ${skuCode} 的近期差评、尺码库存与广告表现，输出优化商品页、短视频脚本和投放建议`,
              })
            }
            onOpenChat={handleOpenChat}
          />
        )}
        {nav === "agents" && (
          <AgentsPage user={user} pendingLaunch={pendingLaunch} />
        )}
        {nav === "harness" && <HarnessPage user={user} />}
        {nav === "monitor" && <MonitorPage user={user} />}
      </main>
    </div>
  );
}
