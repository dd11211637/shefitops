import { useEffect, useState } from "react";
import { AlertTriangle, CheckCircle2, Play, RotateCcw, Shield, XCircle } from "lucide-react";
import { apiRequest, AuthUser } from "../api/client";

interface PlanSummary {
  id: number;
  task_uid: string;
  sku_code: string;
  plan_mode: string;
  status: string;
  conflict_count: number;
  total_cost_usd: number;
  total_latency_ms: number;
  created_at: string;
}

interface StepDetail {
  id: number;
  step_key: string;
  agent_name: string;
  status: string;
  retry_count: number;
  cost_usd: number;
  latency_ms: number;
  tool_calls_json: Array<Record<string, unknown>>;
  first_attempt_json: Record<string, unknown> | null;
  output_json: Record<string, unknown> | null;
  validation_history_json: Array<Record<string, unknown>>;
  error_reason: string | null;
}

interface PlanDetail {
  id: number;
  task_uid: string;
  sku_code: string;
  status: string;
  conflict_report_json: Array<{
    conflict_code: string;
    involved_steps: string[];
    message: string;
    suggested_action: string;
  }>;
  steps: StepDetail[];
}

interface ApprovalRow {
  id: number;
  plan_id: number;
  sku_code: string;
  status: string;
  action_hash: string;
  base_listing_version: number;
  active_rule_version: number;
  target_channel: string;
}

function statusPill(status: string): string {
  const map: Record<string, string> = {
    SUCCEEDED: "bg-emerald-100 text-emerald-800 border-emerald-200",
    COMPLETED: "bg-emerald-100 text-emerald-800 border-emerald-200",
    APPROVED: "bg-emerald-100 text-emerald-800 border-emerald-200",
    AWAITING_APPROVAL: "bg-blue-100 text-blue-800 border-blue-200",
    PENDING_CONFIRM: "bg-blue-100 text-blue-800 border-blue-200",
    PAUSED_BY_DEPENDENCY: "bg-amber-100 text-amber-800 border-amber-200",
    PARTIAL_PAUSED: "bg-amber-100 text-amber-800 border-amber-200",
    NEEDS_HUMAN: "bg-rose-100 text-rose-800 border-rose-200",
    FAILED: "bg-rose-100 text-rose-800 border-rose-200",
    REJECTED: "bg-rose-100 text-rose-800 border-rose-200",
  };
  return map[status] || "bg-slate-100 text-slate-700 border-slate-200";
}

export default function AgentsPage({ user }: { user: AuthUser }) {
  const isAdmin = user.role === "admin";
  const [tab, setTab] = useState<"dag" | "approvals">("dag");
  const [plans, setPlans] = useState<PlanSummary[]>([]);
  const [selectedPlan, setSelectedPlan] = useState<PlanDetail | null>(null);
  const [selectedStep, setSelectedStep] = useState<StepDetail | null>(null);
  const [approvals, setApprovals] = useState<ApprovalRow[]>([]);

  const [skuCode, setSkuCode] = useState("SW-SHAPE-001");
  const [mode, setMode] = useState<"new_launch" | "patrol_partial">("new_launch");
  const [goalText, setGoalText] = useState("优化塑身衣防卷边卖点与尺码引导，制定保守投放方案");
  const [running, setRunning] = useState(false);
  const [rejectReason, setRejectReason] = useState("尺码说明还需补充冷水手洗建议");
  const [captureExp, setCaptureExp] = useState(true);
  const [msg, setMsg] = useState("");
  const [error, setError] = useState("");

  const loadAll = async () => {
    try {
      const [pRes, aRes] = await Promise.all([
        apiRequest<{ items: PlanSummary[] }>("/api/agent/plans?limit=20"),
        apiRequest<{ items: ApprovalRow[] }>("/api/approvals?limit=20"),
      ]);
      setPlans(pRes.items);
      setApprovals(aRes.items);
      if (!selectedPlan && pRes.items.length > 0) {
        const d = await apiRequest<PlanDetail>(`/api/agent/plans/${pRes.items[0].id}`);
        setSelectedPlan(d);
      }
    } catch (e) {
      setError(e instanceof Error ? e.message : "加载任务失败");
    }
  };

  useEffect(() => {
    void loadAll();
  }, []);

  const launchPlan = async () => {
    try {
      setRunning(true);
      setError("");
      setMsg("");
      const detail = await apiRequest<PlanDetail>("/api/agent/plans", {
        method: "POST",
        body: JSON.stringify({ sku_id: skuCode, mode, goal_text: goalText, window_days: 7 }),
      });
      setSelectedPlan(detail);
      setSelectedStep(null);
      setMsg(`任务 #${detail.id} 已执行，当前状态：${detail.status}`);
      await loadAll();
    } catch (e) {
      setError(e instanceof Error ? e.message : "发起 Agent 任务失败");
    } finally {
      setRunning(false);
    }
  };

  const handleResume = async (planId: number) => {
    try {
      setRunning(true);
      setError("");
      const detail = await apiRequest<PlanDetail>(`/api/agent/plans/${planId}/resume`, {
        method: "POST",
        body: JSON.stringify({ override_patch: {} }),
      });
      setSelectedPlan(detail);
      setMsg(`任务 #${planId} 已从失败节点恢复，当前状态：${detail.status}`);
      await loadAll();
    } catch (e) {
      setError(e instanceof Error ? e.message : "断点恢复失败");
    } finally {
      setRunning(false);
    }
  };

  const handleApprove = async (task: ApprovalRow) => {
    try {
      setError("");
      const res = await apiRequest<{ status: string; apply_result: Record<string, unknown> }>(
        `/api/approvals/${task.id}/approve`,
        {
          method: "POST",
          body: JSON.stringify({ expected_action_hash: task.action_hash }),
        }
      );
      setMsg(`审批单 #${task.id} 已发布：${JSON.stringify(res.apply_result)}`);
      await loadAll();
    } catch (e) {
      setError(e instanceof Error ? e.message : "审批确认失败（可能命中 409 版本漂移或重复确认）");
    }
  };

  const handleReject = async (task: ApprovalRow) => {
    try {
      setError("");
      const res = await apiRequest<{ experience_draft_id: number | null }>(
        `/api/approvals/${task.id}/reject`,
        {
          method: "POST",
          body: JSON.stringify({
            reject_reason: rejectReason,
            create_experience: captureExp,
            experience_title: `审批驳回经验（${task.sku_code}）`,
            experience_note: rejectReason,
            experience_bucket: "kb_experience",
          }),
        }
      );
      setMsg(
        `审批单 #${task.id} 已驳回` +
          (res.experience_draft_id ? `，并沉淀经验草稿 #${res.experience_draft_id}` : "")
      );
      await loadAll();
    } catch (e) {
      setError(e instanceof Error ? e.message : "驳回失败");
    }
  };

  const stepMap = Object.fromEntries((selectedPlan?.steps || []).map((s) => [s.step_key, s]));

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-xl font-bold text-slate-900">03 Agent 层 · 主子 DAG 编排与 HITL 审批</h2>
          <p className="text-sm text-slate-500">
            01 选品 → (02 Listing // 03 素材 并行) → 冲突检测 → 04 广告 → action_hash 人工确认
          </p>
        </div>
        <div className="inline-flex rounded-lg border bg-white p-1 text-sm">
          <button
            onClick={() => setTab("dag")}
            className={`px-3 py-1 rounded-md font-medium ${
              tab === "dag" ? "bg-slate-900 text-white" : "text-slate-600"
            }`}
          >
            DAG 编排与轨迹
          </button>
          <button
            onClick={() => setTab("approvals")}
            className={`px-3 py-1 rounded-md font-medium ${
              tab === "approvals" ? "bg-slate-900 text-white" : "text-slate-600"
            }`}
          >
            HITL 审批队列 ({approvals.filter((a) => a.status === "PENDING_CONFIRM").length})
          </button>
        </div>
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

      {tab === "dag" ? (
        <>
          {/* Launch Form */}
          <div className="bg-white p-4 rounded-xl border border-slate-200 shadow-sm grid grid-cols-1 md:grid-cols-5 gap-3">
            <input
              value={skuCode}
              onChange={(e) => setSkuCode(e.target.value)}
              className="border rounded-lg px-3 py-2 text-sm font-mono"
              placeholder="SKU 编码"
            />
            <select
              value={mode}
              onChange={(e) => setMode(e.target.value as "new_launch" | "patrol_partial")}
              className="border rounded-lg px-3 py-2 text-sm"
            >
              <option value="new_launch">new_launch（全链路）</option>
              <option value="patrol_partial">patrol_partial（局部子图）</option>
            </select>
            <input
              value={goalText}
              onChange={(e) => setGoalText(e.target.value)}
              className="border rounded-lg px-3 py-2 text-sm md:col-span-2"
              placeholder="业务目标"
            />
            <button
              disabled={running}
              onClick={launchPlan}
              className="inline-flex items-center justify-center gap-1.5 px-4 py-2 rounded-lg bg-brand-600 text-white text-sm font-medium hover:bg-brand-700 disabled:opacity-50"
            >
              <Play className="w-4 h-4" />
              {running ? "执行中..." : "发起编排任务"}
            </button>
          </div>

          {/* DAG Flow Visualization */}
          {selectedPlan && (
            <div className="bg-white p-5 rounded-xl border border-slate-200 shadow-sm space-y-4">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex items-center gap-2">
                  <span className="font-semibold text-slate-900">
                    Plan #{selectedPlan.id} · {selectedPlan.sku_code}
                  </span>
                  <span className={`px-2 py-0.5 text-xs rounded-full border ${statusPill(selectedPlan.status)}`}>
                    {selectedPlan.status}
                  </span>
                </div>
                {(selectedPlan.status === "PARTIAL_PAUSED" ||
                  selectedPlan.status === "NEEDS_HUMAN" ||
                  selectedPlan.status === "FAILED") && (
                  <button
                    disabled={running}
                    onClick={() => handleResume(selectedPlan.id)}
                    className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-amber-600 text-white text-xs font-medium hover:bg-amber-700"
                  >
                    <RotateCcw className="w-3.5 h-3.5" />
                    从失败节点原位恢复（Resume）
                  </button>
                )}
              </div>

              {/* Clean CSS Grid DAG */}
              <div className="grid grid-cols-1 md:grid-cols-4 gap-3 items-center">
                {["product_research"].map((key) => {
                  const s = stepMap[key];
                  return (
                    <button
                      key={key}
                      onClick={() => s && setSelectedStep(s)}
                      className="p-3 rounded-xl border text-left hover:border-brand-500 transition bg-slate-50"
                    >
                      <div className="text-xs text-slate-500">Step 01</div>
                      <div className="font-semibold text-sm">选品调研</div>
                      {s && (
                        <span className={`mt-2 inline-block px-2 py-0.5 text-xs rounded border ${statusPill(s.status)}`}>
                          {s.status} (retry:{s.retry_count})
                        </span>
                      )}
                    </button>
                  );
                })}

                <div className="space-y-3">
                  {["listing_optimize", "creative_pack"].map((key, idx) => {
                    const s = stepMap[key];
                    return (
                      <button
                        key={key}
                        onClick={() => s && setSelectedStep(s)}
                        className="w-full p-3 rounded-xl border text-left hover:border-brand-500 transition bg-slate-50"
                      >
                        <div className="text-xs text-slate-500">
                          Step 0{idx + 2} · 并行扇出
                        </div>
                        <div className="font-semibold text-sm">
                          {key === "listing_optimize" ? "Listing 优化" : "素材包制作"}
                        </div>
                        {s && (
                          <span className={`mt-1.5 inline-block px-2 py-0.5 text-xs rounded border ${statusPill(s.status)}`}>
                            {s.status} (retry:{s.retry_count})
                          </span>
                        )}
                      </button>
                    );
                  })}
                </div>

                {["ads_diagnosis"].map((key) => {
                  const s = stepMap[key];
                  return (
                    <button
                      key={key}
                      onClick={() => s && setSelectedStep(s)}
                      className="p-3 rounded-xl border text-left hover:border-brand-500 transition bg-slate-50"
                    >
                      <div className="text-xs text-slate-500">Step 04 · 扇入后执行</div>
                      <div className="font-semibold text-sm">广告诊断与预算</div>
                      {s && (
                        <span className={`mt-2 inline-block px-2 py-0.5 text-xs rounded border ${statusPill(s.status)}`}>
                          {s.status} (retry:{s.retry_count})
                        </span>
                      )}
                    </button>
                  );
                })}

                <div className="p-3 rounded-xl border bg-slate-900 text-white">
                  <div className="text-xs text-slate-400">汇总验收 & HITL</div>
                  <div className="font-semibold text-sm mt-0.5">跨产物冲突检测 + 审批挂起</div>
                  <div className="text-xs mt-2 text-amber-300">
                    冲突记录：{selectedPlan.conflict_report_json.length} 条
                  </div>
                </div>
              </div>

              {selectedPlan.conflict_report_json.length > 0 && (
                <div className="p-3 rounded-lg bg-amber-50 border border-amber-200 space-y-1">
                  <div className="text-xs font-semibold text-amber-900 flex items-center gap-1.5">
                    <AlertTriangle className="w-4 h-4" />
                    跨产物冲突报告
                  </div>
                  {selectedPlan.conflict_report_json.map((c, i) => (
                    <div key={i} className="text-xs text-amber-800">
                      <span className="font-mono font-semibold">{c.conflict_code}</span>: {c.message}
                    </div>
                  ))}
                </div>
              )}

              {/* Step Detail Drawer (Before/After Retry Diff) */}
              {selectedStep && (
                <div className="p-4 rounded-xl border border-slate-200 bg-slate-50 space-y-3">
                  <div className="flex items-center justify-between">
                    <h4 className="font-semibold text-sm">
                      节点详情：{selectedStep.step_key}（耗时 {selectedStep.latency_ms}ms · 成本 $
                      {selectedStep.cost_usd.toFixed(6)}）
                    </h4>
                    <button
                      onClick={() => setSelectedStep(null)}
                      className="text-xs text-slate-500"
                    >
                      收起
                    </button>
                  </div>
                  {selectedStep.error_reason && (
                    <div className="text-xs text-rose-700 bg-rose-50 p-2 rounded border border-rose-200">
                      {selectedStep.error_reason}
                    </div>
                  )}
                  <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
                    <div>
                      <div className="text-xs font-semibold text-rose-700 mb-1">
                        首稿产出（first_attempt_json）
                      </div>
                      <pre className="bg-white border p-2.5 rounded text-xs overflow-auto max-h-60">
                        {JSON.stringify(selectedStep.first_attempt_json, null, 2)}
                      </pre>
                    </div>
                    <div>
                      <div className="text-xs font-semibold text-emerald-700 mb-1">
                        校验通过终稿（output_json）
                      </div>
                      <pre className="bg-white border p-2.5 rounded text-xs overflow-auto max-h-60">
                        {JSON.stringify(selectedStep.output_json, null, 2)}
                      </pre>
                    </div>
                  </div>
                </div>
              )}
            </div>
          )}

          {/* Plan History */}
          <div className="bg-white rounded-xl border border-slate-200 shadow-sm p-4">
            <h3 className="font-semibold text-slate-800 mb-3 text-sm">历史编排任务</h3>
            <div className="space-y-2">
              {plans.map((p) => (
                <div
                  key={p.id}
                  onClick={async () => {
                    const d = await apiRequest<PlanDetail>(`/api/agent/plans/${p.id}`);
                    setSelectedPlan(d);
                    setSelectedStep(null);
                  }}
                  className="p-3 rounded-lg border hover:bg-slate-50 cursor-pointer flex items-center justify-between text-xs"
                >
                  <div>
                    <span className="font-mono font-semibold text-brand-700">#{p.id}</span>{" "}
                    <span className="font-medium">{p.sku_code}</span> · {p.plan_mode}
                  </div>
                  <div className="flex items-center gap-3">
                    <span className="text-slate-500">${p.total_cost_usd.toFixed(5)}</span>
                    <span className={`px-2 py-0.5 rounded border ${statusPill(p.status)}`}>
                      {p.status}
                    </span>
                  </div>
                </div>
              ))}
            </div>
          </div>
        </>
      ) : (
        /* HITL Approvals Tab */
        <div className="bg-white rounded-xl border border-slate-200 shadow-sm p-4 space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h3 className="font-semibold text-slate-800 flex items-center gap-2">
              <Shield className="w-4 h-4 text-brand-600" />
              发布审批队列（action_hash 防篡改 + 版本漂移校验）
            </h3>
            {isAdmin && (
              <div className="flex items-center gap-2 text-xs">
                <input
                  value={rejectReason}
                  onChange={(e) => setRejectReason(e.target.value)}
                  className="border rounded px-2 py-1 w-56"
                  placeholder="驳回原因"
                />
                <label className="inline-flex items-center gap-1">
                  <input
                    type="checkbox"
                    checked={captureExp}
                    onChange={(e) => setCaptureExp(e.target.checked)}
                  />
                  驳回沉淀经验
                </label>
              </div>
            )}
          </div>
          <div className="space-y-2.5">
            {approvals.map((a) => (
              <div
                key={a.id}
                className="p-3 rounded-lg border flex flex-wrap items-center justify-between gap-3 text-xs"
              >
                <div className="space-y-0.5">
                  <div className="font-semibold text-slate-900">
                    审批单 #{a.id} · {a.sku_code}（Plan #{a.plan_id}）
                  </div>
                  <div className="font-mono text-slate-500">
                    hash:{a.action_hash.slice(0, 14)}... · listing_v{a.base_listing_version} · rule_v
                    {a.active_rule_version}
                  </div>
                </div>
                <div className="flex items-center gap-2">
                  <span className={`px-2 py-0.5 rounded border ${statusPill(a.status)}`}>
                    {a.status}
                  </span>
                  {isAdmin && a.status === "PENDING_CONFIRM" && (
                    <>
                      <button
                        onClick={() => handleApprove(a)}
                        className="inline-flex items-center gap-1 px-2.5 py-1 rounded bg-emerald-600 text-white hover:bg-emerald-700"
                      >
                        <CheckCircle2 className="w-3.5 h-3.5" />
                        确认发布
                      </button>
                      <button
                        onClick={() => handleReject(a)}
                        className="inline-flex items-center gap-1 px-2.5 py-1 rounded bg-rose-600 text-white hover:bg-rose-700"
                      >
                        <XCircle className="w-3.5 h-3.5" />
                        驳回
                      </button>
                    </>
                  )}
                </div>
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}
