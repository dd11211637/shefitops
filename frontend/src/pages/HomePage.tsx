import { useEffect, useState } from "react";
import {
  AlertCircle,
  ArrowRight,
  Check,
  Copy,
  FileText,
  Flame,
  Megaphone,
  Search,
  Sparkles,
  TrendingDown,
  Video,
} from "lucide-react";
import { apiRequest } from "../api/client";
import promptTemplates from "../data/promptTemplates.json";

interface QuickSku {
  sku_code: string;
  title: string;
  category: string;
  inventory_risk_level: string;
  metrics_7d: {
    bad_review_rate_7d_pct: number | null;
    roas_7d: number | null;
  };
}

interface PromptTemplate {
  id: string;
  category: string;
  title: string;
  summary: string;
  recommended_mode: string;
  prompt: string;
  source: string;
}

import type { NavKey } from "../App";

interface HomePageProps {
  onLaunchTask: (payload: {
    skuCode: string;
    mode: "new_launch" | "patrol_partial";
    goalText: string;
  }) => void;
  onOpenChat: (payload: {
    skuCode: string;
    initialPrompt: string;
    autoSend?: boolean;
  }) => void;
  onNavigate: (nav: NavKey) => void;
}

const MODES = [
  {
    id: "full",
    label: "全链路整改",
    mode: "new_launch" as const,
    icon: Sparkles,
    placeholder: "描述你想解决的经营问题，例如：针对最近卷边差评改写英文商品页、重新设计 TikTok 视频脚本并给出广告止损建议",
  },
  {
    id: "listing",
    label: "英文 Listing 优化",
    mode: "patrol_partial" as const,
    icon: FileText,
    placeholder: "例如：优化标题与五点卖点，补充欧美尺码避坑 FAQ，严格规避 TikTok/Meta 违禁词",
  },
  {
    id: "creative",
    label: "短视频脚本 & 主图生图",
    mode: "patrol_partial" as const,
    icon: Video,
    placeholder: "例如：围绕坐下不卷边痛点写 15 秒 TikTok 带货口播脚本，并一键生成欧美棚拍风商品主图",
  },
  {
    id: "ads",
    label: "广告止损诊断",
    mode: "patrol_partial" as const,
    icon: Megaphone,
    placeholder: "例如：结合当前尺码库存与退货率，评估 Meta/TikTok 广告是否需要降预算或暂停，并给出止损线",
  },
];

const QUICK_SCENES = [
  {
    title: "差评暴涨一键救火",
    desc: "定位核心差评痛点，同步改写商品页、脚本并拦截广告空烧",
    tag: "推荐",
    sku: "SW-SHAPE-001",
    mode: "new_launch" as const,
    goal: "针对近期腰边卷边与偏小差评，重写英文商品页与尺码避坑 FAQ，配套防卷边 TikTok 实穿脚本，并在缺码高退货下制定保守广告止损方案。",
    gradient: "from-rose-50 to-pink-50 border-rose-100",
    accent: "text-rose-600",
  },
  {
    title: "新品冷启动全套物料",
    desc: "一次性生成市场洞察、英文详情页、带货脚本、主图提示词与测款预算",
    tag: "新品",
    sku: "SW-JEANS-001",
    mode: "new_launch" as const,
    goal: "围绕欧美女性梨形身材无腰隙卖点，生成新品上架英文 Listing、短视频分镜脚本、主图提示词与首批测款广告预算分配。",
    gradient: "from-violet-50 to-indigo-50 border-violet-100",
    accent: "text-violet-600",
  },
  {
    title: "泳装防透肉文案升级",
    desc: "结合真实评论与防晒衬里参数，降低因透肉和偏小引发的退货",
    tag: "降退货",
    sku: "SW-SWIM-001",
    mode: "patrol_partial" as const,
    goal: "重点强化双层衬里不透肉与长躯干选码建议，输出高转化英文五点卖点与尺码问答。",
    gradient: "from-sky-50 to-cyan-50 border-sky-100",
    accent: "text-sky-600",
  },
  {
    title: "低样本新品防编造测试",
    desc: "评论少于 5 条时自动启用数据纪律保护，绝不编造虚假好评比例",
    tag: "防幻觉",
    sku: "SW-SWIM-002",
    mode: "new_launch" as const,
    goal: "评估新品当前反馈与风险，样本不足时严格标注暂不输出统计百分比，仅基于面料与版型给出保守上架文案。",
    gradient: "from-amber-50 to-orange-50 border-amber-100",
    accent: "text-amber-600",
  },
];

export default function HomePage({ onLaunchTask, onOpenChat, onNavigate }: HomePageProps) {
  const [skus, setSkus] = useState<QuickSku[]>([]);
  const [selectedSku, setSelectedSku] = useState("SW-SHAPE-001");
  const [activeModeId, setActiveModeId] = useState("full");
  const [goalText, setGoalText] = useState("");
  const [pendingApprovals, setPendingApprovals] = useState(0);
  const [openAlerts, setOpenAlerts] = useState(0);
  const [livePublicSignals, setLivePublicSignals] = useState(0);

  // Inspiration prompt library (CC0 from kangise/ecommerce-ai-skills)
  const templates = promptTemplates as PromptTemplate[];
  const categories = ["全部", ...Array.from(new Set(templates.map((t) => t.category)))];
  const [tplCat, setTplCat] = useState("全部");
  const [copiedId, setCopiedId] = useState<string | null>(null);

  useEffect(() => {
    Promise.all([
      apiRequest<{ items: QuickSku[] }>("/api/products"),
      apiRequest<{
        kpis: {
          pending_approvals: number;
          open_patrol_alerts: number;
          live_public_signals?: number;
        };
      }>("/api/analytics/overview"),
    ])
      .then(([prodRes, ovRes]) => {
        setSkus(prodRes.items);
        if (prodRes.items.length > 0 && !prodRes.items.some((s) => s.sku_code === selectedSku)) {
          setSelectedSku(prodRes.items[0].sku_code);
        }
        setPendingApprovals(ovRes.kpis.pending_approvals);
        setOpenAlerts(ovRes.kpis.open_patrol_alerts);
        setLivePublicSignals(ovRes.kpis.live_public_signals ?? 0);
      })
      .catch(() => {
        // Keep page clean even if background stats fail
      });
  }, []);

  const currentMode = MODES.find((m) => m.id === activeModeId) || MODES[0];

  const handleSubmit = () => {
    const finalGoal = goalText.trim() || currentMode.placeholder.replace(/^例如：/, "");
    onOpenChat({
      skuCode: selectedSku,
      initialPrompt: finalGoal,
      autoSend: true,
    });
  };

  const handleLaunchFull = () => {
    const finalGoal = goalText.trim() || currentMode.placeholder.replace(/^例如：/, "");
    onLaunchTask({
      skuCode: selectedSku,
      mode: currentMode.mode,
      goalText: finalGoal,
    });
  };

  const handleCopy = (tpl: PromptTemplate) => {
    void navigator.clipboard.writeText(tpl.prompt);
    setCopiedId(tpl.id);
    setTimeout(() => setCopiedId(null), 1800);
  };

  const filteredTemplates =
    tplCat === "全部" ? templates : templates.filter((t) => t.category === tplCat);

  const riskySkus = skus.filter(
    (s) =>
      (s.metrics_7d.bad_review_rate_7d_pct ?? 0) >= 35 ||
      (s.metrics_7d.roas_7d !== null && s.metrics_7d.roas_7d < 1.2)
  );

  return (
    <div className="max-w-5xl mx-auto space-y-10 pb-10">
      {/* Alert strip (only when something needs attention) */}
      {(openAlerts > 0 || pendingApprovals > 0 || riskySkus.length > 0) && (
        <div className="flex flex-wrap items-center justify-between gap-3 px-4 py-2.5 rounded-xl bg-gradient-to-r from-violet-50 via-fuchsia-50 to-rose-50 border border-fuchsia-100 text-xs">
          <div className="flex items-center gap-2 text-slate-700">
            <AlertCircle className="w-4 h-4 text-rose-500 shrink-0" />
            <span>
              当前有 <strong className="text-rose-600">{riskySkus.length}</strong> 款商品出现差评或低 ROI 预警
              {pendingApprovals > 0 && (
                <>
                  ，另有 <strong className="text-violet-700">{pendingApprovals}</strong> 份 AI 方案待确认发布
                </>
              )}
              {livePublicSignals > 0 && (
                <>
                  ，已同步 <strong className="text-emerald-700">{livePublicSignals}</strong> 条欧美实时公域情报
                </>
              )}
            </span>
          </div>
          <div className="flex items-center gap-3">
            <button
              onClick={() => onNavigate("data")}
              className="text-emerald-700 font-medium hover:underline"
            >
              公域情报 →
            </button>
            <button
              onClick={() => onNavigate("monitor")}
              className="text-rose-600 font-medium hover:underline"
            >
              查看预警 →
            </button>
            <button
              onClick={() => onNavigate("agents")}
              className="text-violet-700 font-medium hover:underline"
            >
              去审批 →
            </button>
          </div>
        </div>
      )}

      {/* LinkFox-style Hero Section */}
      <section className="pt-4 space-y-6 text-center">
        <div className="space-y-2">
          <h1 className="text-3xl md:text-4xl font-bold tracking-tight text-slate-900">
            从一条差评，到欧美爆单
          </h1>
          <p className="text-sm text-slate-500">
            专为欧美跨境女装打造 · 自动诊断差评与广告亏损，一键生成合规英文商品页、TikTok 脚本与投放方案
          </p>
        </div>

        {/* Mode Selector Pills */}
        <div className="flex flex-wrap items-center justify-center gap-2">
          {MODES.map((m) => {
            const Icon = m.icon;
            const active = m.id === activeModeId;
            return (
              <button
                key={m.id}
                onClick={() => setActiveModeId(m.id)}
                className={`inline-flex items-center gap-1.5 px-4 py-2 rounded-full text-sm font-medium transition ${
                  active
                    ? "bg-gradient-to-r from-violet-600 to-fuchsia-600 text-white shadow-md shadow-violet-200"
                    : "bg-white text-slate-600 border border-slate-200 hover:border-violet-300 hover:text-violet-700"
                }`}
              >
                <Icon className="w-4 h-4" />
                {m.label}
              </button>
            );
          })}
        </div>

        {/* Central Task Input Card */}
        <div className="bg-white rounded-2xl border border-slate-200/90 shadow-lg shadow-violet-100/60 p-4 text-left transition focus-within:border-violet-400 focus-within:ring-4 focus-within:ring-violet-100">
          <textarea
            rows={3}
            value={goalText}
            onChange={(e) => setGoalText(e.target.value)}
            placeholder={currentMode.placeholder}
            className="w-full resize-none border-0 focus:ring-0 focus:outline-none text-sm text-slate-800 placeholder:text-slate-400"
          />
          <div className="flex flex-wrap items-center justify-between gap-3 pt-3 border-t border-slate-100">
            <div className="flex flex-wrap items-center gap-2">
              <span className="text-xs text-slate-500">选择商品：</span>
              <select
                value={selectedSku}
                onChange={(e) => setSelectedSku(e.target.value)}
                className="text-xs font-medium bg-slate-50 border border-slate-200 rounded-lg px-2.5 py-1.5 text-slate-700 focus:outline-none focus:border-violet-400"
              >
                {skus.length === 0 ? (
                  <option value="SW-SHAPE-001">SW-SHAPE-001 · 高腰无痕塑身衣</option>
                ) : (
                  skus.map((s) => (
                    <option key={s.sku_code} value={s.sku_code}>
                      {s.sku_code} · {s.title.slice(0, 28)}
                      {(s.metrics_7d.bad_review_rate_7d_pct ?? 0) >= 35 ? " [差评预警]" : ""}
                    </option>
                  ))
                )}
              </select>
              <span className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-violet-50 text-violet-700 text-xs font-medium">
                <Sparkles className="w-3.5 h-3.5" />
                自动合规审查 + 防冲突校验
              </span>
            </div>

            <div className="flex items-center gap-2">
              <button
                onClick={handleLaunchFull}
                className="inline-flex items-center gap-1 px-3.5 py-2 rounded-xl bg-violet-50 border border-violet-200 text-violet-700 text-xs font-semibold hover:bg-violet-100 transition"
              >
                全链路审批方案
              </button>
              <button
                onClick={handleSubmit}
                className="inline-flex items-center gap-1.5 px-5 py-2 rounded-xl bg-gradient-to-r from-violet-600 to-fuchsia-600 text-white text-sm font-semibold hover:opacity-95 shadow-sm transition"
              >
                进入 AI 对话
                <ArrowRight className="w-4 h-4" />
              </button>
            </div>
          </div>
        </div>
      </section>

      {/* Quick Operational Tools (4 Scenario Cards) */}
      <section className="space-y-3">
        <div className="flex items-center justify-between">
          <h2 className="text-base font-bold text-slate-900">高频运营场景 · 一键直达</h2>
          <button
            onClick={() => onNavigate("data")}
            className="text-xs text-slate-500 hover:text-violet-700"
          >
            查看全部商品健康度 →
          </button>
        </div>
        <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-4 gap-4">
          {QUICK_SCENES.map((scene) => (
            <button
              key={scene.title}
              onClick={() =>
                onLaunchTask({
                  skuCode: scene.sku,
                  mode: scene.mode,
                  goalText: scene.goal,
                })
              }
              className={`group text-left p-4 rounded-2xl border bg-gradient-to-br ${scene.gradient} hover:shadow-md transition flex flex-col justify-between min-h-[144px]`}
            >
              <div className="space-y-1.5">
                <div className="flex items-center justify-between">
                  <span className={`text-xs font-semibold ${scene.accent}`}>{scene.tag}</span>
                  <span className="text-[11px] font-mono text-slate-500">{scene.sku}</span>
                </div>
                <div className="font-bold text-sm text-slate-900">{scene.title}</div>
                <p className="text-xs text-slate-600 leading-relaxed">{scene.desc}</p>
              </div>
              <div className={`mt-3 text-xs font-semibold ${scene.accent} flex items-center gap-1`}>
                立即体验
                <ArrowRight className="w-3.5 h-3.5 group-hover:translate-x-0.5 transition" />
              </div>
            </button>
          ))}
        </div>
      </section>

      {/* Operational Inspiration Library (Reused CC0 from kangise/ecommerce-ai-skills) */}
      <section className="space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h2 className="text-base font-bold text-slate-900 flex items-center gap-2">
              <Flame className="w-4 h-4 text-fuchsia-600" />
              跨境运营实战模板库
            </h2>
            <p className="text-xs text-slate-500">
              精选自开源跨境电商 AI 实战知识库（CC0 协议），可直接一键套用到上方工作台或复制使用
            </p>
          </div>
          <div className="flex items-center gap-1.5 text-xs text-slate-400">
            <Search className="w-3.5 h-3.5" />
            共 {filteredTemplates.length} 套实操模板
          </div>
        </div>

        {/* Category Filter Chips */}
        <div className="flex flex-wrap gap-2">
          {categories.map((cat) => (
            <button
              key={cat}
              onClick={() => setTplCat(cat)}
              className={`px-3.5 py-1.5 rounded-full text-xs font-medium transition ${
                tplCat === cat
                  ? "bg-slate-900 text-white"
                  : "bg-white text-slate-600 border border-slate-200 hover:border-slate-300"
              }`}
            >
              {cat}
            </button>
          ))}
        </div>

        {/* Template Grid */}
        <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
          {filteredTemplates.slice(0, 9).map((tpl) => (
            <div
              key={tpl.id}
              className="bg-white rounded-2xl border border-slate-200/80 p-4 hover:shadow-md hover:border-violet-200 transition flex flex-col justify-between"
            >
              <div className="space-y-2">
                <div className="flex items-center justify-between gap-2">
                  <span className="px-2.5 py-0.5 rounded-full bg-violet-50 text-violet-700 text-[11px] font-medium">
                    {tpl.category}
                  </span>
                  <TrendingDown className="w-3.5 h-3.5 text-slate-300" />
                </div>
                <div className="font-semibold text-sm text-slate-900 line-clamp-1">{tpl.title}</div>
                <p className="text-xs text-slate-500 line-clamp-3 leading-relaxed">{tpl.summary}</p>
              </div>

              <div className="flex items-center justify-between gap-2 mt-4 pt-3 border-t border-slate-100">
                <button
                  onClick={() => handleCopy(tpl)}
                  className="inline-flex items-center gap-1 text-xs text-slate-500 hover:text-slate-800"
                >
                  {copiedId === tpl.id ? (
                    <>
                      <Check className="w-3.5 h-3.5 text-emerald-600" />
                      <span className="text-emerald-600">已复制</span>
                    </>
                  ) : (
                    <>
                      <Copy className="w-3.5 h-3.5" />
                      复制指令
                    </>
                  )}
                </button>
                <button
                  onClick={() =>
                    onOpenChat({
                      skuCode: selectedSku,
                      initialPrompt: tpl.prompt,
                      autoSend: false,
                    })
                  }
                  className="text-xs font-semibold text-violet-700 hover:text-fuchsia-600"
                >
                  套用到对话 →
                </button>
              </div>
            </div>
          ))}
        </div>
      </section>
    </div>
  );
}
