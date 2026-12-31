import { useEffect, useState } from "react";
import {
  AlertTriangle,
  Check,
  CheckCircle2,
  Copy,
  Download,
  FileText,
  Image as ImageIcon,
  Loader2,
  Megaphone,
  Play,
  RotateCcw,
  ShieldCheck,
  Sparkles,
  Video,
  XCircle,
} from "lucide-react";
import { apiRequest, AuthUser } from "../api/client";
import type { PendingLaunch } from "../App";

interface PlanSummary {
  id: number;
  sku_code: string;
  plan_mode: string;
  status: string;
  conflict_count: number;
  total_cost_usd: number;
  created_at: string;
}

interface StepDetail {
  id: number;
  step_key: string;
  status: string;
  retry_count: number;
  cost_usd: number;
  latency_ms: number;
  first_attempt_json: Record<string, unknown> | null;
  output_json: Record<string, unknown> | null;
  error_reason: string | null;
}

interface PlanDetail {
  id: number;
  sku_code: string;
  status: string;
  conflict_report_json: Array<{
    conflict_code: string;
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
}

const STATUS_ZH: Record<string, { text: string; cls: string }> = {
  SUCCEEDED: { text: "已完成", cls: "bg-emerald-50 text-emerald-700 border-emerald-200" },
  COMPLETED: { text: "已发布", cls: "bg-emerald-50 text-emerald-700 border-emerald-200" },
  APPROVED: { text: "已确认发布", cls: "bg-emerald-50 text-emerald-700 border-emerald-200" },
  AWAITING_APPROVAL: { text: "待店长确认", cls: "bg-violet-50 text-violet-700 border-violet-200" },
  PENDING_CONFIRM: { text: "待确认发布", cls: "bg-violet-50 text-violet-700 border-violet-200" },
  PAUSED_BY_DEPENDENCY: { text: "等待上游修复", cls: "bg-amber-50 text-amber-700 border-amber-200" },
  PARTIAL_PAUSED: { text: "已暂停待人工", cls: "bg-amber-50 text-amber-700 border-amber-200" },
  NEEDS_HUMAN: { text: "需人工介入", cls: "bg-rose-50 text-rose-700 border-rose-200" },
  FAILED: { text: "执行异常", cls: "bg-rose-50 text-rose-700 border-rose-200" },
  REJECTED: { text: "已驳回", cls: "bg-slate-100 text-slate-600 border-slate-200" },
  SKIPPED: { text: "本次跳过", cls: "bg-slate-50 text-slate-400 border-slate-200" },
};

const FIT_ZH: Record<string, string> = {
  size_up: "建议拍大一码",
  true_to_size: "按正常尺码选择",
  size_down: "建议拍小一码",
  unknown: "样本不足，暂不确定",
  unspecified: "未指定",
};

const ADS_REC_ZH: Record<string, { label: string; cls: string }> = {
  scale: { label: "建议放量扩投", cls: "bg-emerald-100 text-emerald-800" },
  test_cautious: { label: "建议小额谨慎测款", cls: "bg-sky-100 text-sky-800" },
  hold: { label: "建议稳住观察（禁止扩量）", cls: "bg-amber-100 text-amber-800" },
  pause: { label: "建议立即暂停止损", cls: "bg-rose-100 text-rose-800" },
};

function StatusTag({ status }: { status: string }) {
  const item = STATUS_ZH[status] || { text: status, cls: "bg-slate-100 text-slate-600 border-slate-200" };
  return (
    <span className={`inline-flex items-center px-2.5 py-0.5 rounded-full text-xs font-medium border ${item.cls}`}>
      {item.text}
    </span>
  );
}

export default function AgentsPage({
  user,
  pendingLaunch,
}: {
  user: AuthUser;
  pendingLaunch: PendingLaunch | null;
}) {
  const isAdmin = user.role === "admin";
  const [tab, setTab] = useState<"result" | "approvals">("result");
  const [plans, setPlans] = useState<PlanSummary[]>([]);
  const [selectedPlan, setSelectedPlan] = useState<PlanDetail | null>(null);
  const [approvals, setApprovals] = useState<ApprovalRow[]>([]);

  const [skuCode, setSkuCode] = useState("SW-SHAPE-001");
  const [mode, setMode] = useState<"new_launch" | "patrol_partial">("new_launch");
  const [goalText, setGoalText] = useState("针对近期卷边差评改写英文商品页、制作防卷边短视频脚本并制定广告止损方案");
  const [running, setRunning] = useState(false);
  const [copiedKey, setCopiedKey] = useState<string | null>(null);

  const [rejectReason, setRejectReason] = useState("尺码说明请补充冷水手洗与防滑护理建议");
  const [captureExp, setCaptureExp] = useState(true);
  const [msg, setMsg] = useState("");
  const [error, setError] = useState("");
  const [genImgLoading, setGenImgLoading] = useState(false);
  const [genImgResult, setGenImgResult] = useState<{
    image_data_url: string;
    provider: string;
    model: string;
    file_name: string;
    latency_ms: number;
    fallback_note: string | null;
  } | null>(null);

  const loadAll = async (selectId?: number) => {
    try {
      const [pRes, aRes] = await Promise.all([
        apiRequest<{ items: PlanSummary[] }>("/api/agent/plans?limit=15"),
        apiRequest<{ items: ApprovalRow[] }>("/api/approvals?limit=20"),
      ]);
      setPlans(pRes.items);
      setApprovals(aRes.items);
      const targetId = selectId ?? selectedPlan?.id ?? pRes.items[0]?.id;
      if (targetId) {
        const d = await apiRequest<PlanDetail>(`/api/agent/plans/${targetId}`);
        setSelectedPlan(d);
      }
    } catch (e) {
      setError(e instanceof Error ? e.message : "加载方案列表失败");
    }
  };

  useEffect(() => {
    void loadAll();
  }, []);

  const executePlan = async (sku: string, planMode: "new_launch" | "patrol_partial", goal: string) => {
    try {
      setRunning(true);
      setError("");
      setMsg("AI 运营团队正在协同分析评论、重写合规文案并核对库存与广告数据，请稍候...");
      const detail = await apiRequest<PlanDetail>("/api/agent/plans", {
        method: "POST",
        body: JSON.stringify({ sku_id: sku, mode: planMode, goal_text: goal, window_days: 7 }),
      });
      setSelectedPlan(detail);
      setTab("result");
      setMsg("方案已生成完毕！已自动通过合规审查与跨模块口径校验。");
      await loadAll(detail.id);
    } catch (e) {
      setError(e instanceof Error ? e.message : "生成方案失败");
      setMsg("");
    } finally {
      setRunning(false);
    }
  };

  useEffect(() => {
    if (pendingLaunch) {
      setSkuCode(pendingLaunch.skuCode);
      setMode(pendingLaunch.mode);
      setGoalText(pendingLaunch.goalText);
      void executePlan(pendingLaunch.skuCode, pendingLaunch.mode, pendingLaunch.goalText);
    }
  }, [pendingLaunch?.nonce]);

  const copyText = (key: string, text: string) => {
    void navigator.clipboard.writeText(text);
    setCopiedKey(key);
    setTimeout(() => setCopiedKey(null), 1800);
  };

  const handleGenerateMainImage = async (prompt: string, negativePrompt: string, sku: string) => {
    try {
      setGenImgLoading(true);
      setError("");
      const res = await apiRequest<{
        image_data_url: string;
        provider: string;
        model: string;
        file_name: string;
        latency_ms: number;
        fallback_note: string | null;
      }>("/api/creative/generate-image", {
        method: "POST",
        body: JSON.stringify({
          prompt,
          negative_prompt: negativePrompt,
          sku_code: sku,
        }),
      });
      setGenImgResult(res);
      setMsg(
        res.fallback_note
          ? `主图生成成功！${res.fallback_note}`
          : "主图生成成功！可直接预览或下载原图。"
      );
    } catch (e) {
      setError(e instanceof Error ? e.message : "主图生成失败");
    } finally {
      setGenImgLoading(false);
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
      setMsg("已从中断节点恢复执行，已完成的环节直接复用无需重复生成。");
      await loadAll(planId);
    } catch (e) {
      setError(e instanceof Error ? e.message : "恢复执行失败");
    } finally {
      setRunning(false);
    }
  };

  const handleApprove = async (task: ApprovalRow) => {
    try {
      setError("");
      await apiRequest(`/api/approvals/${task.id}/approve`, {
        method: "POST",
        body: JSON.stringify({ expected_action_hash: task.action_hash }),
      });
      setMsg(`商品 ${task.sku_code} 的新版方案已安全发布生效！`);
      await loadAll();
    } catch (e) {
      setError(e instanceof Error ? e.message : "发布校验未通过（规则或商品版本已变动，请重新生成方案）");
    }
  };

  const handleReject = async (task: ApprovalRow) => {
    try {
      setError("");
      await apiRequest(`/api/approvals/${task.id}/reject`, {
        method: "POST",
        body: JSON.stringify({
          reject_reason: rejectReason,
          create_experience: captureExp,
          experience_title: `${task.sku_code} 文案复核经验`,
          experience_note: rejectReason,
          experience_bucket: "kb_experience",
        }),
      });
      setMsg(
        captureExp
          ? `已驳回方案，并把你的修改意见沉淀到「巡检预警与复盘」的经验池中。`
          : `已驳回方案。`
      );
      await loadAll();
    } catch (e) {
      setError(e instanceof Error ? e.message : "驳回失败");
    }
  };

  const stepMap = Object.fromEntries((selectedPlan?.steps || []).map((s) => [s.step_key, s]));
  const research = stepMap["product_research"]?.output_json as Record<string, any> | null;
  const listing = stepMap["listing_optimize"]?.output_json as Record<string, any> | null;
  const creative = stepMap["creative_pack"]?.output_json as Record<string, any> | null;
  const ads = stepMap["ads_diagnosis"]?.output_json as Record<string, any> | null;

  const pendingCount = approvals.filter((a) => a.status === "PENDING_CONFIRM").length;

  return (
    <div className="max-w-6xl mx-auto space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold text-slate-900">AI 运营方案与发布审批</h1>
          <p className="text-sm text-slate-500">
            一键生成可直接复制上架的英文商品页、TikTok 脚本、主图提示词与广告止损计划
          </p>
        </div>
        <div className="inline-flex rounded-xl bg-white border border-slate-200 p-1 text-xs font-medium">
          <button
            onClick={() => setTab("result")}
            className={`px-4 py-1.5 rounded-lg ${
              tab === "result" ? "bg-violet-600 text-white" : "text-slate-600"
            }`}
          >
            成品方案工作台
          </button>
          <button
            onClick={() => setTab("approvals")}
            className={`px-4 py-1.5 rounded-lg flex items-center gap-1.5 ${
              tab === "approvals" ? "bg-violet-600 text-white" : "text-slate-600"
            }`}
          >
            待确认发布
            {pendingCount > 0 && (
              <span className="px-1.5 py-0.2 rounded-full bg-rose-500 text-white text-[10px]">
                {pendingCount}
              </span>
            )}
          </button>
        </div>
      </div>

      {error && (
        <div className="p-3.5 rounded-xl bg-rose-50 border border-rose-200 text-rose-700 text-sm">
          {error}
        </div>
      )}
      {msg && (
        <div className="p-3.5 rounded-xl bg-violet-50 border border-violet-200 text-violet-800 text-sm flex items-center gap-2">
          <Sparkles className="w-4 h-4 shrink-0" />
          {msg}
        </div>
      )}

      {tab === "result" ? (
        <>
          {/* Compact Launch Bar */}
          <div className="bg-white p-4 rounded-2xl border border-slate-200/80 shadow-sm grid grid-cols-1 md:grid-cols-6 gap-3">
            <input
              value={skuCode}
              onChange={(e) => setSkuCode(e.target.value)}
              className="border border-slate-200 rounded-xl px-3 py-2 text-sm font-medium"
              placeholder="商品编码"
            />
            <select
              value={mode}
              onChange={(e) => setMode(e.target.value as "new_launch" | "patrol_partial")}
              className="border border-slate-200 rounded-xl px-3 py-2 text-sm"
            >
              <option value="new_launch">全套爆款方案</option>
              <option value="patrol_partial">快速局部诊断</option>
            </select>
            <input
              value={goalText}
              onChange={(e) => setGoalText(e.target.value)}
              className="border border-slate-200 rounded-xl px-3 py-2 text-sm md:col-span-3"
              placeholder="描述你的优化目标"
            />
            <button
              disabled={running}
              onClick={() => executePlan(skuCode, mode, goalText)}
              className="inline-flex items-center justify-center gap-1.5 px-4 py-2 rounded-xl bg-gradient-to-r from-violet-600 to-fuchsia-600 text-white text-sm font-semibold hover:opacity-95 disabled:opacity-50"
            >
              <Play className="w-4 h-4" />
              {running ? "生成中..." : "生成方案"}
            </button>
          </div>

          {selectedPlan && (
            <div className="space-y-5">
              {/* Step Progress Bar */}
              <div className="bg-white rounded-2xl border border-slate-200/80 p-4 flex flex-wrap items-center justify-between gap-3">
                <div className="flex flex-wrap items-center gap-3">
                  <span className="font-bold text-slate-900">
                    方案 #{selectedPlan.id} · {selectedPlan.sku_code}
                  </span>
                  <StatusTag status={selectedPlan.status} />
                  <span className="text-xs text-slate-400">
                    {[
                      { k: "product_research", n: "1.痛点诊断" },
                      { k: "listing_optimize", n: "2.英文商品页" },
                      { k: "creative_pack", n: "3.视频与主图" },
                      { k: "ads_diagnosis", n: "4.广告止损" },
                    ].map((st) => {
                      const s = stepMap[st.k];
                      return (
                        <span key={st.k} className="mr-3">
                          {st.n}：
                          <strong className="text-slate-700">
                            {STATUS_ZH[s?.status || ""]?.text || "待执行"}
                          </strong>
                          {s && s.retry_count > 0 && (
                            <span className="text-amber-600 ml-0.5">(自动修正{s.retry_count}次)</span>
                          )}
                        </span>
                      );
                    })}
                  </span>
                </div>

                {(selectedPlan.status === "PARTIAL_PAUSED" ||
                  selectedPlan.status === "NEEDS_HUMAN" ||
                  selectedPlan.status === "FAILED") && (
                  <button
                    disabled={running}
                    onClick={() => handleResume(selectedPlan.id)}
                    className="inline-flex items-center gap-1.5 px-3.5 py-1.5 rounded-xl bg-amber-500 text-white text-xs font-semibold hover:bg-amber-600"
                  >
                    <RotateCcw className="w-3.5 h-3.5" />
                    继续完成未完步骤
                  </button>
                )}
              </div>

              {selectedPlan.conflict_report_json.length > 0 && (
                <div className="p-4 rounded-2xl bg-amber-50 border border-amber-200 text-xs text-amber-900 space-y-1">
                  <div className="font-bold flex items-center gap-1.5">
                    <AlertTriangle className="w-4 h-4 text-amber-600" />
                    系统自动拦截并修正了以下口径冲突
                  </div>
                  {selectedPlan.conflict_report_json.map((c, i) => (
                    <div key={i}>• {c.message}</div>
                  ))}
                </div>
              )}

              {/* Finished Business Output Cards (Zero raw JSON!) */}
              <div className="grid grid-cols-1 lg:grid-cols-2 gap-5">
                {/* 1. Listing Card */}
                {listing && (
                  <div className="bg-white rounded-2xl border border-slate-200/80 shadow-sm p-5 space-y-4">
                    <div className="flex items-center justify-between">
                      <div className="flex items-center gap-2 font-bold text-slate-900 text-sm">
                        <FileText className="w-4 h-4 text-violet-600" />
                        英文商品页优化稿（可直接上架）
                      </div>
                      <button
                        onClick={() =>
                          copyText(
                            "listing",
                            `${listing.title}\n\n${(listing.bullets || []).map((b: string) => `• ${b}`).join("\n")}`
                          )
                        }
                        className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-slate-100 hover:bg-slate-200 text-xs text-slate-700"
                      >
                        {copiedKey === "listing" ? (
                          <><Check className="w-3.5 h-3.5 text-emerald-600" /> 已复制</>
                        ) : (
                          <><Copy className="w-3.5 h-3.5" /> 一键复制</>
                        )}
                      </button>
                    </div>

                    <div className="p-3 rounded-xl bg-violet-50/60 border border-violet-100">
                      <div className="text-[11px] text-violet-600 font-medium mb-1">商品标题</div>
                      <div className="font-semibold text-sm text-slate-900">{listing.title}</div>
                    </div>

                    <div className="space-y-1.5">
                      <div className="text-xs font-semibold text-slate-600">五点核心卖点</div>
                      <ul className="space-y-1.5 text-xs text-slate-700">
                        {(listing.bullets || []).map((b: string, i: number) => (
                          <li key={i} className="flex gap-2">
                            <span className="text-violet-500 font-bold">•</span>
                            <span>{b}</span>
                          </li>
                        ))}
                      </ul>
                    </div>

                    <div className="space-y-1.5">
                      <div className="text-xs font-semibold text-slate-600">
                        尺码避坑问答（口径：{FIT_ZH[listing.fit_stance] || listing.fit_stance}）
                      </div>
                      {(listing.size_faq || []).map((faq: { question: string; answer: string }, i: number) => (
                        <div key={i} className="p-2.5 rounded-xl bg-slate-50 text-xs space-y-0.5">
                          <div className="font-semibold text-slate-800">Q: {faq.question}</div>
                          <div className="text-slate-600">A: {faq.answer}</div>
                        </div>
                      ))}
                    </div>

                    <div className="flex flex-wrap gap-1.5 pt-1">
                      {(listing.seo_keywords || []).map((kw: string, i: number) => (
                        <span
                          key={i}
                          className="px-2 py-0.5 rounded-md bg-slate-100 text-slate-600 text-[11px]"
                        >
                          #{kw}
                        </span>
                      ))}
                    </div>
                  </div>
                )}

                {/* 2. TikTok Script & LinkFox-Ready Image Prompt Card */}
                {creative && (
                  <div className="bg-white rounded-2xl border border-slate-200/80 shadow-sm p-5 space-y-4">
                    <div className="flex items-center justify-between">
                      <div className="flex items-center gap-2 font-bold text-slate-900 text-sm">
                        <Video className="w-4 h-4 text-fuchsia-600" />
                        TikTok 带货脚本 & 主图生图提示词
                      </div>
                      <span className="text-[11px] px-2 py-0.5 rounded-full bg-emerald-50 text-emerald-700">
                        口径对齐：{FIT_ZH[creative.fit_stance] || creative.fit_stance}
                      </span>
                    </div>

                    <div className="grid grid-cols-2 gap-2.5 text-xs">
                      <div className="p-2.5 rounded-xl bg-fuchsia-50/70 border border-fuchsia-100">
                        <div className="text-[11px] text-fuchsia-600 font-medium">A 版广告标题</div>
                        <div className="font-semibold text-slate-800 mt-0.5">{creative.ad_headline_a}</div>
                      </div>
                      <div className="p-2.5 rounded-xl bg-fuchsia-50/70 border border-fuchsia-100">
                        <div className="text-[11px] text-fuchsia-600 font-medium">B 版广告标题</div>
                        <div className="font-semibold text-slate-800 mt-0.5">{creative.ad_headline_b}</div>
                      </div>
                    </div>

                    {creative.tiktok_script && (
                      <div className="space-y-2">
                        <div className="text-xs font-semibold text-slate-700">
                          前 3 秒钩子：{creative.tiktok_script.hook_3s}
                        </div>
                        <div className="space-y-1.5">
                          {(creative.tiktok_script.scenes || []).map(
                            (sc: { sec: string; visual: string; voiceover: string }, i: number) => (
                              <div key={i} className="p-2.5 rounded-xl bg-slate-50 text-xs flex gap-3">
                                <span className="font-mono font-semibold text-violet-600 shrink-0">
                                  {sc.sec}
                                </span>
                                <div className="space-y-0.5">
                                  <div className="text-slate-500">画面：{sc.visual}</div>
                                  <div className="text-slate-800 font-medium">口播：{sc.voiceover}</div>
                                </div>
                              </div>
                            )
                          )}
                        </div>
                      </div>
                    )}

                    {creative.main_image_prompt && (
                      <div className="p-3 rounded-xl bg-slate-50 border border-slate-200/80 space-y-2.5">
                        <div className="flex flex-wrap items-center justify-between gap-2">
                          <span className="text-xs font-semibold text-slate-700 flex items-center gap-1.5">
                            <ImageIcon className="w-3.5 h-3.5 text-violet-600" />
                            商品主图方案（支持一键直接生图）
                          </span>
                          <div className="flex items-center gap-2">
                            <button
                              onClick={() =>
                                copyText(
                                  "prompt",
                                  `${creative.main_image_prompt.subject}, ${creative.main_image_prompt.lighting} --no ${creative.main_image_prompt.negative_prompt}`
                                )
                              }
                              className="inline-flex items-center gap-1 text-xs text-slate-500 hover:text-slate-800"
                            >
                              {copiedKey === "prompt" ? "已复制" : "复制提示词"}
                            </button>
                            <button
                              disabled={genImgLoading}
                              onClick={() =>
                                void handleGenerateMainImage(
                                  `${creative.main_image_prompt.subject}, ${creative.main_image_prompt.lighting}, e-commerce studio product photography`,
                                  creative.main_image_prompt.negative_prompt || "",
                                  selectedPlan.sku_code
                                )
                              }
                              className="inline-flex items-center gap-1 px-3 py-1 rounded-lg bg-gradient-to-r from-violet-600 to-fuchsia-600 text-white text-xs font-semibold hover:opacity-95 disabled:opacity-50"
                            >
                              {genImgLoading ? (
                                <><Loader2 className="w-3.5 h-3.5 animate-spin" /> 生图中...</>
                              ) : (
                                <><Sparkles className="w-3.5 h-3.5" /> 一键生成主图</>
                              )}
                            </button>
                          </div>
                        </div>
                        <div className="text-xs text-slate-700">
                          <strong>画面主体：</strong>
                          {creative.main_image_prompt.subject}
                        </div>
                        <div className="flex flex-wrap gap-1.5">
                          {(creative.main_image_prompt.callout_badges || []).map((b: string, i: number) => (
                            <span
                              key={i}
                              className="px-2 py-0.5 rounded bg-white border text-[11px] text-slate-600"
                            >
                              卖点角标：{b}
                            </span>
                          ))}
                        </div>
                        {genImgResult && (
                          <div className="pt-2 space-y-2 border-t border-slate-200/80">
                            <img
                              src={genImgResult.image_data_url}
                              alt="AI 生成的商品主图"
                              className="w-full max-w-sm rounded-xl border border-slate-200 shadow-sm"
                            />
                            <div className="flex items-center justify-between text-[11px] text-slate-500">
                              <span>
                                引擎：
                                {genImgResult.provider === "modelscope"
                                  ? "魔搭云端高清商拍"
                                  : genImgResult.provider === "gemini"
                                    ? "Google Gemini"
                                    : "本机 RTX 4070"}{" "}
                                · {(genImgResult.latency_ms / 1000).toFixed(1)}s
                              </span>
                              <a
                                href={genImgResult.image_data_url}
                                download={genImgResult.file_name}
                                className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-violet-600 text-white font-medium hover:bg-violet-700"
                              >
                                <Download className="w-3 h-3" />
                                下载原图
                              </a>
                            </div>
                          </div>
                        )}
                      </div>
                    )}
                  </div>
                )}

                {/* 3. Ads Budget & Stop-Loss Card */}
                {ads && (
                  <div className="bg-white rounded-2xl border border-slate-200/80 shadow-sm p-5 space-y-4">
                    <div className="flex items-center justify-between">
                      <div className="flex items-center gap-2 font-bold text-slate-900 text-sm">
                        <Megaphone className="w-4 h-4 text-amber-600" />
                        广告投放与止损建议
                      </div>
                      <span
                        className={`px-2.5 py-1 rounded-full text-xs font-semibold ${
                          ADS_REC_ZH[ads.recommendation]?.cls || "bg-slate-100 text-slate-700"
                        }`}
                      >
                        {ADS_REC_ZH[ads.recommendation]?.label || ads.recommendation}
                      </span>
                    </div>

                    <div className="text-xs text-slate-700 bg-slate-50 p-3 rounded-xl leading-relaxed">
                      {ads.rationale_zh}
                    </div>

                    <div className="space-y-2">
                      <div className="text-xs font-semibold text-slate-600">
                        建议日预算：${ads.daily_budget_usd} / 天
                      </div>
                      {(ads.channel_allocations || []).map(
                        (ch: { ad_platform: string; share_pct: number; objective: string }, i: number) => (
                          <div key={i} className="space-y-1">
                            <div className="flex justify-between text-xs">
                              <span className="font-medium text-slate-800">
                                {ch.ad_platform} · {ch.objective}
                              </span>
                              <span className="font-semibold text-violet-700">{ch.share_pct}%</span>
                            </div>
                            <div className="h-2 bg-slate-100 rounded-full overflow-hidden">
                              <div
                                className="h-full bg-gradient-to-r from-violet-500 to-fuchsia-500 rounded-full"
                                style={{ width: `${ch.share_pct}%` }}
                              />
                            </div>
                          </div>
                        )
                      )}
                    </div>

                    <div className="space-y-1">
                      <div className="text-xs font-semibold text-rose-700">自动止损红线</div>
                      <ul className="space-y-1 text-xs text-slate-600">
                        {(ads.stop_loss_rules || []).map((r: string, i: number) => (
                          <li key={i}>• {r}</li>
                        ))}
                      </ul>
                    </div>
                  </div>
                )}

                {/* 4. Product Research Evidence Card */}
                {research && (
                  <div className="bg-white rounded-2xl border border-slate-200/80 shadow-sm p-5 space-y-4">
                    <div className="flex items-center justify-between">
                      <div className="font-bold text-slate-900 text-sm">选品与评论证据摘要</div>
                      <span className="text-xs text-slate-500">
                        有效评论 {research.sample_count} 条
                      </span>
                    </div>
                    {research.insufficient_evidence ? (
                      <div className="p-3 rounded-xl bg-amber-50 border border-amber-200 text-xs text-amber-800">
                        近期有效评论不足 5 条，已自动启用防编造保护，不输出统计百分比。
                      </div>
                    ) : (
                      <div className="space-y-2.5">
                        {(research.top_pain_points || []).slice(0, 3).map((pp: any, i: number) => (
                          <div key={i} className="p-3 rounded-xl bg-slate-50 text-xs space-y-1">
                            <div className="flex justify-between font-semibold text-slate-800">
                              <span>痛点：{pp.pain_point}</span>
                              <span className="text-rose-600">
                                {pp.count} 条 ({pp.share_pct}%)
                              </span>
                            </div>
                            {pp.sample_quotes?.[0] && (
                              <p className="text-slate-500 italic">“{pp.sample_quotes[0]}”</p>
                            )}
                          </div>
                        ))}
                      </div>
                    )}
                  </div>
                )}
              </div>
            </div>
          )}

          {/* History strip */}
          {plans.length > 0 && (
            <div className="bg-white rounded-2xl border border-slate-200/80 p-4">
              <div className="text-xs font-bold text-slate-600 mb-2.5">最近生成的方案</div>
              <div className="flex flex-wrap gap-2">
                {plans.slice(0, 8).map((p) => (
                  <button
                    key={p.id}
                    onClick={() => loadAll(p.id)}
                    className={`px-3 py-1.5 rounded-xl border text-xs transition ${
                      selectedPlan?.id === p.id
                        ? "bg-violet-50 border-violet-300 text-violet-800 font-semibold"
                        : "bg-slate-50 border-slate-200 text-slate-600 hover:bg-slate-100"
                    }`}
                  >
                    #{p.id} {p.sku_code} · {STATUS_ZH[p.status]?.text || p.status}
                  </button>
                ))}
              </div>
            </div>
          )}
        </>
      ) : (
        /* Clean HITL Approvals Queue */
        <div className="bg-white rounded-2xl border border-slate-200/80 shadow-sm p-5 space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="flex items-center gap-2 font-bold text-slate-900 text-sm">
              <ShieldCheck className="w-4 h-4 text-emerald-600" />
              上架发布审批队列（任何线上改动必须经店长确认）
            </div>
            {isAdmin && (
              <div className="flex items-center gap-2 text-xs">
                <input
                  value={rejectReason}
                  onChange={(e) => setRejectReason(e.target.value)}
                  className="border border-slate-200 rounded-lg px-2.5 py-1.5 w-60"
                  placeholder="驳回原因（可选）"
                />
                <label className="inline-flex items-center gap-1.5 text-slate-600">
                  <input
                    type="checkbox"
                    checked={captureExp}
                    onChange={(e) => setCaptureExp(e.target.checked)}
                  />
                  记住这条经验
                </label>
              </div>
            )}
          </div>

          <div className="space-y-3">
            {approvals.length === 0 ? (
              <div className="text-sm text-slate-400 py-6 text-center">暂无待确认的发布方案</div>
            ) : (
              approvals.map((a) => (
                <div
                  key={a.id}
                  className="p-4 rounded-xl border border-slate-200/80 bg-slate-50/60 flex flex-wrap items-center justify-between gap-3"
                >
                  <div className="space-y-1">
                    <div className="font-semibold text-sm text-slate-900">
                      {a.sku_code} 新版运营方案（来自方案 #{a.plan_id}）
                    </div>
                    <div className="text-xs text-emerald-700 flex items-center gap-1.5">
                      <CheckCircle2 className="w-3.5 h-3.5" />
                      已通过合规词审查与版本防篡改校验（商品 v{a.base_listing_version} · 合规库 v
                      {a.active_rule_version}）
                    </div>
                  </div>
                  <div className="flex items-center gap-2">
                    <StatusTag status={a.status} />
                    {isAdmin && a.status === "PENDING_CONFIRM" && (
                      <>
                        <button
                          onClick={() => handleApprove(a)}
                          className="inline-flex items-center gap-1 px-3.5 py-1.5 rounded-xl bg-emerald-600 text-white text-xs font-semibold hover:bg-emerald-700"
                        >
                          <CheckCircle2 className="w-3.5 h-3.5" />
                          确认发布
                        </button>
                        <button
                          onClick={() => handleReject(a)}
                          className="inline-flex items-center gap-1 px-3.5 py-1.5 rounded-xl bg-white border border-rose-200 text-rose-600 text-xs font-semibold hover:bg-rose-50"
                        >
                          <XCircle className="w-3.5 h-3.5" />
                          驳回
                        </button>
                      </>
                    )}
                  </div>
                </div>
              ))
            )}
          </div>
        </div>
      )}
    </div>
  );
}
