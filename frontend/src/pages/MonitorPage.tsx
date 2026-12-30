import { useEffect, useState } from "react";
import { ArrowUpRight, BellRing, Flame, ShieldCheck, Users } from "lucide-react";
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
    total_cost_usd: number;
    avg_latency_ms: number;
  };
}

interface EvalReport {
  total_cases: number;
  baseline: {
    schema_pass_rate_pct: number;
    compliance_block_leak_rate_pct: number;
    evidence_accuracy_pct: number;
    conflict_detection_rate_pct: number;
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
  status: string;
}

interface ExpRow {
  id: number;
  title: string;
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

const ALERT_ZH: Record<string, string> = {
  bad_review_spike: "近 7 天差评率飙升",
  pain_point_spike: "单一痛点集中爆发",
  low_roas: "广告持续低回报预警",
  stockout_risk: "核心尺码缺货风险",
};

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
      setError(e instanceof Error ? e.message : "加载巡检数据失败");
    }
  };

  useEffect(() => {
    void loadAll();
  }, []);

  const triggerSpike = async () => {
    try {
      setMsg("正在演练差评突增并执行全店自动巡检...");
      const res = await apiRequest<{
        injected_reviews: number;
        patrol: { alerts_created_count: number; cooldown_skipped_count: number };
      }>("/api/patrol/simulate-spike", {
        method: "POST",
        body: JSON.stringify({ sku_code: "SW-SHAPE-001", trigger_partial_agent: false }),
      });
      setMsg(
        `演练完成：注入 ${res.injected_reviews} 条模拟差评，触发新告警 ${res.patrol.alerts_created_count} 条（冷却去重跳过 ${res.patrol.cooldown_skipped_count} 条）`
      );
      await loadAll();
    } catch (e) {
      setError(e instanceof Error ? e.message : "演练触发失败");
      setMsg("");
    }
  };

  const promoteExp = async (draftId: number) => {
    try {
      await apiRequest(`/api/experiences/${draftId}/promote`, {
        method: "POST",
        body: JSON.stringify({}),
      });
      setMsg("该条运营复盘经验已正式收录进品牌知识库，后续 AI 将自动遵守。");
      await loadAll();
    } catch (e) {
      setError(e instanceof Error ? e.message : "收录经验失败");
    }
  };

  const chartData = evalRep
    ? [
        {
          metric: "输出格式完整率",
          普通直出: evalRep.baseline.schema_pass_rate_pct,
          SheFitOps护栏: evalRep.harness.schema_pass_rate_pct,
        },
        {
          metric: "违禁词漏检率(越低越好)",
          普通直出: evalRep.baseline.compliance_block_leak_rate_pct,
          SheFitOps护栏: evalRep.harness.compliance_block_leak_rate_pct,
        },
        {
          metric: "数据引用准确率",
          普通直出: evalRep.baseline.evidence_accuracy_pct,
          SheFitOps护栏: evalRep.harness.evidence_accuracy_pct,
        },
        {
          metric: "跨模块冲突检出率",
          普通直出: evalRep.baseline.conflict_detection_rate_pct,
          SheFitOps护栏: evalRep.harness.conflict_detection_rate_pct,
        },
      ]
    : [];

  return (
    <div className="max-w-6xl mx-auto space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold text-slate-900">自动巡检与效果复盘</h1>
          <p className="text-sm text-slate-500">
            全天候监控差评与广告异常，直观查看 AI 合规拦截效果并把人工审核经验沉淀回知识库
          </p>
        </div>
        {isAdmin && (
          <button
            onClick={triggerSpike}
            className="inline-flex items-center gap-1.5 px-4 py-2 rounded-xl bg-rose-600 text-white text-xs font-semibold hover:bg-rose-700 shadow-sm"
          >
            <Flame className="w-4 h-4" />
            模拟差评突增并巡检
          </button>
        )}
      </div>

      {error && (
        <div className="p-3 rounded-xl bg-rose-50 border border-rose-200 text-rose-700 text-sm">
          {error}
        </div>
      )}
      {msg && (
        <div className="p-3 rounded-xl bg-emerald-50 border border-emerald-200 text-emerald-800 text-sm">
          {msg}
        </div>
      )}

      {overview && (
        <div className="grid grid-cols-2 md:grid-cols-4 gap-4">
          <div className="bg-white p-4 rounded-2xl border border-slate-200/80 shadow-sm">
            <div className="text-xs text-slate-500">已生成运营方案</div>
            <div className="text-2xl font-bold text-slate-900 mt-1">{overview.kpis.total_plans}</div>
          </div>
          <div className="bg-white p-4 rounded-2xl border border-slate-200/80 shadow-sm">
            <div className="text-xs text-slate-500">待店长确认方案</div>
            <div className="text-2xl font-bold text-violet-600 mt-1">
              {overview.kpis.pending_approvals}
            </div>
          </div>
          <div className="bg-white p-4 rounded-2xl border border-slate-200/80 shadow-sm">
            <div className="text-xs text-slate-500">累计 AI 算力花费</div>
            <div className="text-2xl font-bold text-emerald-700 mt-1">
              ${overview.kpis.total_cost_usd.toFixed(4)}
            </div>
          </div>
          <div className="bg-white p-4 rounded-2xl border border-slate-200/80 shadow-sm">
            <div className="text-xs text-slate-500">单步平均生成耗时</div>
            <div className="text-2xl font-bold text-slate-900 mt-1">
              {(overview.kpis.avg_latency_ms / 1000).toFixed(1)} 秒
            </div>
          </div>
        </div>
      )}

      {/* Guardrail Effectiveness Chart */}
      <div className="bg-white p-5 rounded-2xl border border-slate-200/80 shadow-sm">
        <div className="flex flex-wrap items-center justify-between gap-2 mb-4">
          <div className="font-bold text-sm text-slate-900 flex items-center gap-2">
            <ShieldCheck className="w-4 h-4 text-violet-600" />
            AI 合规与防错效果实测对比（{evalRep?.total_cases ?? 0} 项女装实战场景）
          </div>
          <span className="text-xs text-slate-400">
            单次平均成本约 ${evalRep?.harness.avg_cost_usd ?? 0}
          </span>
        </div>
        <div className="h-64 w-full">
          <ResponsiveContainer width="100%" height="100%">
            <BarChart data={chartData}>
              <CartesianGrid strokeDasharray="3 3" stroke="#f1f5f9" />
              <XAxis dataKey="metric" tick={{ fontSize: 12 }} />
              <YAxis domain={[0, 100]} unit="%" />
              <Tooltip />
              <Legend />
              <Bar dataKey="普通直出" fill="#cbd5e1" radius={[6, 6, 0, 0]} />
              <Bar dataKey="SheFitOps护栏" fill="#7c3aed" radius={[6, 6, 0, 0]} />
            </BarChart>
          </ResponsiveContainer>
        </div>
      </div>

      {/* Patrol Alerts + Experience Promotion */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-5">
        <div className="bg-white p-5 rounded-2xl border border-slate-200/80 shadow-sm space-y-3">
          <div className="font-bold text-sm text-slate-900 flex items-center gap-2">
            <BellRing className="w-4 h-4 text-rose-500" />
            全店异常巡检记录（24 小时内同问题自动防重复打扰）
          </div>
          <div className="max-h-56 overflow-y-auto space-y-2 text-xs">
            {alerts.length === 0 ? (
              <div className="text-slate-400 py-4 text-center">当前全店表现稳定，暂无异常告警</div>
            ) : (
              alerts.map((a) => (
                <div
                  key={a.id}
                  className="p-3 rounded-xl bg-slate-50 flex items-center justify-between"
                >
                  <div>
                    <span className="font-semibold text-slate-900">{a.sku_code}</span> ·{" "}
                    <span className="text-slate-600">{ALERT_ZH[a.alert_type] || a.alert_type}</span>
                  </div>
                  <span
                    className={`px-2 py-0.5 rounded-full text-[11px] font-medium ${
                      a.status === "COOLDOWN_SKIPPED"
                        ? "bg-slate-200 text-slate-600"
                        : "bg-rose-100 text-rose-700"
                    }`}
                  >
                    {a.status === "COOLDOWN_SKIPPED" ? "冷却期内已去重" : "待跟进"}
                  </span>
                </div>
              ))
            )}
          </div>
        </div>

        <div className="bg-white p-5 rounded-2xl border border-slate-200/80 shadow-sm space-y-3">
          <div className="font-bold text-sm text-slate-900 flex items-center gap-2">
            <ArrowUpRight className="w-4 h-4 text-emerald-600" />
            运营复盘经验池（审核驳回意见可一键沉淀）
          </div>
          <div className="max-h-56 overflow-y-auto space-y-2 text-xs">
            {experiences.length === 0 ? (
              <div className="text-slate-400 py-4 text-center">
                暂无经验草稿，在审批页驳回方案并勾选「记住这条经验」即可沉淀
              </div>
            ) : (
              experiences.map((exp) => (
                <div
                  key={exp.id}
                  className="p-3 rounded-xl bg-slate-50 flex items-center justify-between gap-2"
                >
                  <div>
                    <div className="font-semibold text-slate-800">{exp.title}</div>
                    <div className="text-slate-500 mt-0.5">{exp.proposed_rule_or_note}</div>
                  </div>
                  {isAdmin && exp.status === "DRAFT" ? (
                    <button
                      onClick={() => promoteExp(exp.id)}
                      className="px-3 py-1 rounded-lg bg-emerald-600 text-white font-semibold hover:bg-emerald-700 shrink-0"
                    >
                      收录生效
                    </button>
                  ) : (
                    <span className="px-2 py-0.5 rounded-full bg-emerald-50 text-emerald-700 font-medium shrink-0">
                      已收录
                    </span>
                  )}
                </div>
              ))
            )}
          </div>
        </div>
      </div>

      {isAdmin && (
        <div className="bg-white p-5 rounded-2xl border border-slate-200/80 shadow-sm space-y-3">
          <div className="font-bold text-sm text-slate-900 flex items-center gap-2">
            <Users className="w-4 h-4 text-slate-600" />
            团队成员与店铺权限
          </div>
          <div className="grid grid-cols-1 md:grid-cols-2 gap-3 text-xs">
            {users.map((u) => (
              <div key={u.id} className="p-3 rounded-xl bg-slate-50 flex items-center justify-between">
                <div>
                  <span className="font-semibold text-slate-900">{u.username}</span>
                  <span className="ml-2 text-slate-500">
                    {u.role === "admin" ? "店长（全店管理 + 审批发布）" : "运营（仅欧美独立站）"}
                  </span>
                </div>
                <span className="px-2 py-0.5 rounded-full bg-emerald-50 text-emerald-700">
                  {u.is_active ? "正常" : "已停用"}
                </span>
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}
