import { useEffect, useState } from "react";
import { Activity, ArrowUpRight, BellRing, Flame, Users } from "lucide-react";
import {
  Bar,
  BarChart,
  CartesianGrid,
  Legend,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { apiRequest, AuthUser } from "../api/client";

interface OverviewResp {
  kpis: {
    total_plans: number;
    pending_approvals: number;
    open_patrol_alerts: number;
    total_agent_runs: number;
    total_cost_usd: number;
    avg_latency_ms: number;
  };
  cost_by_scope: Array<{ scope: string; runs: number; cost_usd: number; avg_latency_ms: number }>;
}

interface EvalReport {
  run_at: string;
  total_cases: number;
  baseline: {
    schema_pass_rate_pct: number;
    compliance_block_leak_rate_pct: number;
    evidence_accuracy_pct: number;
    conflict_detection_rate_pct: number;
    avg_cost_usd: number;
  };
  harness: {
    schema_pass_rate_pct: number;
    compliance_block_leak_rate_pct: number;
    evidence_accuracy_pct: number;
    conflict_detection_rate_pct: number;
    avg_cost_usd: number;
  };
}

interface AlertRow {
  id: number;
  sku_code: string;
  alert_type: string;
  trigger_key: string;
  status: string;
  created_at: string;
}

interface ExpRow {
  id: number;
  title: string;
  category: string;
  target_bucket: string;
  status: string;
  proposed_rule_or_note: string;
}

interface UserRow {
  id: number;
  username: string;
  role: string;
  allowed_store_ids: number[];
  is_active: boolean;
}

export default function MonitorPage({ user }: { user: AuthUser }) {
  const isAdmin = user.role === "admin";
  const [overview, setOverview] = useState<OverviewResp | null>(null);
  const [evalRep, setEvalRep] = useState<EvalReport | null>(null);
  const [alerts, setAlerts] = useState<AlertRow[]>([]);
  const [experiences, setExperiences] = useState<ExpRow[]>([]);
  const [users, setUsers] = useState<UserRow[]>([]);
  const [msg, setMsg] = useState("");
  const [error, setError] = useState("");

  const loadAll = async () => {
    try {
      setError("");
      const [ov, ev, al, exp] = await Promise.all([
        apiRequest<OverviewResp>("/api/analytics/overview"),
        apiRequest<EvalReport>("/api/evals/latest"),
        apiRequest<{ items: AlertRow[] }>("/api/patrol/alerts?limit=20"),
        apiRequest<{ items: ExpRow[] }>("/api/experiences?limit=20"),
      ]);
      setOverview(ov);
      setEvalRep(ev);
      setAlerts(al.items);
      setExperiences(exp.items);
      if (isAdmin) {
        const uRes = await apiRequest<{ items: UserRow[] }>("/api/users");
        setUsers(uRes.items);
      }
    } catch (e) {
      setError(e instanceof Error ? e.message : "加载监控数据失败");
    }
  };

  useEffect(() => {
    void loadAll();
  }, []);

  const triggerSpike = async () => {
    try {
      setMsg("正在注入 6 条模拟 roll down 差评并执行巡检...");
      const res = await apiRequest<{
        injected_reviews: number;
        patrol: { alerts_created_count: number; cooldown_skipped_count: number };
      }>("/api/patrol/simulate-spike", {
        method: "POST",
        body: JSON.stringify({ sku_code: "SW-SHAPE-001", trigger_partial_agent: false }),
      });
      setMsg(
        `已注入 ${res.injected_reviews} 条模拟差评：新建告警 ${res.patrol.alerts_created_count} 条，冷却跳过 ${res.patrol.cooldown_skipped_count} 条`
      );
      await loadAll();
    } catch (e) {
      setError(e instanceof Error ? e.message : "模拟突增失败");
      setMsg("");
    }
  };

  const promoteExp = async (draftId: number) => {
    try {
      await apiRequest(`/api/experiences/${draftId}/promote`, {
        method: "POST",
        body: JSON.stringify({}),
      });
      setMsg(`经验草稿 #${draftId} 已晋升并生效`);
      await loadAll();
    } catch (e) {
      setError(e instanceof Error ? e.message : "晋升经验失败");
    }
  };

  const evalChartData = evalRep
    ? [
        {
          metric: "Schema 通过率",
          Baseline: evalRep.baseline.schema_pass_rate_pct,
          Harness: evalRep.harness.schema_pass_rate_pct,
        },
        {
          metric: "合规漏检率(越低越好)",
          Baseline: evalRep.baseline.compliance_block_leak_rate_pct,
          Harness: evalRep.harness.compliance_block_leak_rate_pct,
        },
        {
          metric: "证据引用准确率",
          Baseline: evalRep.baseline.evidence_accuracy_pct,
          Harness: evalRep.harness.evidence_accuracy_pct,
        },
        {
          metric: "冲突检出率",
          Baseline: evalRep.baseline.conflict_detection_rate_pct,
          Harness: evalRep.harness.conflict_detection_rate_pct,
        },
      ]
    : [];

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-xl font-bold text-slate-900">监控、Golden Set 评测与权限审计</h2>
          <p className="text-sm text-slate-500">
            运行成本/延迟监控、APScheduler 自动巡检、Baseline vs Harness 回归评测与经验晋升池
          </p>
        </div>
        {isAdmin && (
          <button
            onClick={triggerSpike}
            className="inline-flex items-center gap-1.5 px-4 py-2 rounded-lg bg-rose-600 text-white text-sm font-medium hover:bg-rose-700"
          >
            <Flame className="w-4 h-4" />
            模拟差评突增并立即巡检
          </button>
        )}
      </div>

      {error && (
        <div className="p-3 rounded-lg bg-red-50 border border-red-200 text-red-700 text-sm">
          {error}
        </div>
      )}
      {msg && (
        <div className="p-3 rounded-lg bg-emerald-50 border border-emerald-200 text-emerald-800 text-sm">
          {msg}
        </div>
      )}

      {/* KPI Cards */}
      {overview && (
        <div className="grid grid-cols-2 md:grid-cols-4 gap-4">
          <div className="bg-white p-4 rounded-xl border shadow-sm">
            <div className="text-xs text-slate-500">编排任务总数</div>
            <div className="text-2xl font-bold mt-1">{overview.kpis.total_plans}</div>
          </div>
          <div className="bg-white p-4 rounded-xl border shadow-sm">
            <div className="text-xs text-slate-500">待审批发布单</div>
            <div className="text-2xl font-bold mt-1 text-blue-600">
              {overview.kpis.pending_approvals}
            </div>
          </div>
          <div className="bg-white p-4 rounded-xl border shadow-sm">
            <div className="text-xs text-slate-500">累计 LLM 成本 (USD)</div>
            <div className="text-2xl font-bold mt-1 text-emerald-700">
              ${overview.kpis.total_cost_usd.toFixed(4)}
            </div>
          </div>
          <div className="bg-white p-4 rounded-xl border shadow-sm">
            <div className="text-xs text-slate-500">平均节点耗时</div>
            <div className="text-2xl font-bold mt-1">{overview.kpis.avg_latency_ms} ms</div>
          </div>
        </div>
      )}

      {/* Baseline vs Harness Golden Set Chart */}
      <div className="bg-white p-5 rounded-xl border border-slate-200 shadow-sm">
        <div className="flex items-center justify-between mb-3">
          <h3 className="font-semibold text-slate-800 flex items-center gap-2">
            <Activity className="w-4 h-4 text-brand-600" />
            Golden Set 离线评测对比（{evalRep?.total_cases ?? 0} 条用例：Baseline vs Harness）
          </h3>
          <span className="text-xs text-slate-500">
            单次估算成本：${evalRep?.harness.avg_cost_usd ?? 0}
          </span>
        </div>
        <div className="h-64 w-full">
          <ResponsiveContainer width="100%" height="100%">
            <BarChart data={evalChartData}>
              <CartesianGrid strokeDasharray="3 3" />
              <XAxis dataKey="metric" tick={{ fontSize: 12 }} />
              <YAxis domain={[0, 100]} unit="%" />
              <Tooltip />
              <Legend />
              <Bar dataKey="Baseline" fill="#94a3b8" radius={[4, 4, 0, 0]} />
              <Bar dataKey="Harness" fill="#db2777" radius={[4, 4, 0, 0]} />
            </BarChart>
          </ResponsiveContainer>
        </div>
      </div>

      {/* Patrol Alerts & Experience Promotion Pool */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
        <div className="bg-white p-4 rounded-xl border border-slate-200 shadow-sm">
          <h3 className="font-semibold text-slate-800 mb-3 flex items-center gap-2">
            <BellRing className="w-4 h-4 text-rose-600" />
            巡检告警记录（含 24h 冷却去重）
          </h3>
          <div className="max-h-56 overflow-y-auto space-y-2 text-xs">
            {alerts.length === 0 ? (
              <div className="text-slate-400">暂无巡检告警，可点击右上角按钮模拟触发</div>
            ) : (
              alerts.map((a) => (
                <div key={a.id} className="p-2.5 rounded border bg-slate-50 flex justify-between">
                  <div>
                    <span className="font-mono font-semibold">{a.sku_code}</span> · {a.alert_type}
                  </div>
                  <span className="font-mono text-slate-600">{a.status}</span>
                </div>
              ))
            )}
          </div>
        </div>

        <div className="bg-white p-4 rounded-xl border border-slate-200 shadow-sm">
          <h3 className="font-semibold text-slate-800 mb-3 flex items-center gap-2">
            <ArrowUpRight className="w-4 h-4 text-emerald-600" />
            经验复盘暂存晋升池（experience_drafts）
          </h3>
          <div className="max-h-56 overflow-y-auto space-y-2 text-xs">
            {experiences.length === 0 ? (
              <div className="text-slate-400">暂无经验草稿，在审批页驳回并勾选沉淀经验即可生成</div>
            ) : (
              experiences.map((exp) => (
                <div key={exp.id} className="p-2.5 rounded border bg-slate-50 flex items-center justify-between gap-2">
                  <div>
                    <div className="font-semibold text-slate-800">{exp.title}</div>
                    <div className="text-slate-500">{exp.proposed_rule_or_note}</div>
                  </div>
                  {isAdmin && exp.status === "DRAFT" ? (
                    <button
                      onClick={() => promoteExp(exp.id)}
                      className="px-2.5 py-1 rounded bg-emerald-600 text-white hover:bg-emerald-700 shrink-0"
                    >
                      晋升生效
                    </button>
                  ) : (
                    <span className="font-mono text-slate-500">{exp.status}</span>
                  )}
                </div>
              ))
            )}
          </div>
        </div>
      </div>

      {/* RBAC Users Table (Admin only) */}
      {isAdmin && (
        <div className="bg-white p-4 rounded-xl border border-slate-200 shadow-sm">
          <h3 className="font-semibold text-slate-800 mb-3 flex items-center gap-2">
            <Users className="w-4 h-4 text-slate-700" />
            账号、RBAC 角色与店铺范围（allowed_store_ids）
          </h3>
          <table className="w-full text-xs text-left">
            <thead className="bg-slate-50 text-slate-600">
              <tr>
                <th className="px-3 py-2">用户名</th>
                <th className="px-3 py-2">角色</th>
                <th className="px-3 py-2">授权店铺 IDs</th>
                <th className="px-3 py-2">状态</th>
              </tr>
            </thead>
            <tbody className="divide-y">
              {users.map((u) => (
                <tr key={u.id}>
                  <td className="px-3 py-2 font-medium">{u.username}</td>
                  <td className="px-3 py-2 font-mono">{u.role}</td>
                  <td className="px-3 py-2 font-mono">{JSON.stringify(u.allowed_store_ids)}</td>
                  <td className="px-3 py-2">{u.is_active ? "启用" : "停用"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
