import { useEffect, useState } from "react";
import {
  CheckCircle2,
  ExternalLink,
  Globe,
  RefreshCw,
  Search,
  ShieldAlert,
  Sparkles,
} from "lucide-react";
import { apiRequest } from "../api/client";

interface ProductSummary {
  sku_id: number;
  sku_code: string;
  store_code: string;
  title: string;
  category: string;
  price_usd: number;
  stock_qty: number;
  low_stock_sizes: string[];
  inventory_risk_level: string;
  data_origin: string;
  metrics_7d: {
    reviews_7d: number;
    bad_review_rate_7d_pct: number | null;
    orders_7d: number;
    return_rate_7d_pct: number | null;
    days_of_supply: number | null;
    spend_7d: number;
    roas_7d: number | null;
  };
}

interface SkuOverview {
  product: { sku_code: string; title: string; category: string; price_usd: number };
  reviews_pain_points: {
    sample_count: number;
    insufficient_evidence: boolean;
    bad_review_rate_pct: number | null;
    top_pain_points: Array<{
      pain_point: string;
      count: number;
      share_pct: number | null;
      sample_quotes?: string[];
    }>;
  };
  inventory: {
    stock_qty: number;
    size_stock_json: Record<string, number>;
    low_stock_sizes: string[];
    days_of_supply: number | null;
    inventory_risk_level: string;
  };
  ads_campaigns: Array<{
    ad_platform: string;
    campaign_name: string;
    spend_usd: number;
    roas: number | null;
  }>;
  public_price_benchmark?: {
    sample_count: number;
    our_price_usd: number;
    min_price_usd: number;
    avg_price_usd: number;
    max_price_usd: number;
    position_label: string;
    position_pct: number;
  } | null;
}

interface QuarantineResp {
  by_reason: Record<string, number>;
  reviews_quarantine: Array<{ id: number; reject_reason: string; detail: string }>;
}

interface MarketSignalItem {
  id: number;
  signal_uid: string;
  signal_source: string;
  category: string;
  keyword_or_topic: string;
  metric_name: string;
  metric_value: number | null;
  competitor_price_usd: number | null;
  summary_text: string;
  source_url: string | null;
  data_origin: string;
  observed_date: string;
}

const CAT_LABELS: Record<string, string> = {
  shapewear: "塑身衣",
  swimwear: "泳装",
  jeans: "牛仔裤",
  intimates: "内衣",
};

const STORE_LABELS: Record<string, string> = {
  shopify_us: "欧美独立站",
  amazon_us: "Amazon 美国站",
};

const PAIN_LABELS: Record<string, string> = {
  roll_down: "腰边卷边下滑",
  digging_pain: "勒痕/压迫不适",
  runs_small: "尺码偏小",
  breathability_odor: "闷热/异味",
  see_through: "湿水透肉",
  waist_gap: "后腰空隙",
  cup_fit: "罩杯不合",
  band_tight: "下围偏紧",
};

const REASON_LABELS: Record<string, string> = {
  DUPLICATE_HASH: "重复记录",
  EMPTY_OR_NOISY_TEXT: "空评或无效字符",
  INVALID_RATING: "非法评分",
  UNKNOWN_SKU: "未知商品编码",
  MISSING_REQUIRED_FIELD: "缺少必填项",
  ENCODING_CORRUPTION: "文本乱码",
  INVALID_DATE: "无效日期",
  NEGATIVE_METRIC: "负数异常指标",
};

const DEFAULT_SKU_BY_CAT: Record<string, string> = {
  shapewear: "SW-SHAPE-001",
  intimates: "SW-INTIM-001",
  jeans: "SW-JEANS-001",
  swimwear: "SW-SWIM-001",
};

export default function DataPage({
  onDiagnoseSku,
  onOpenChat,
}: {
  onDiagnoseSku: (skuCode: string) => void;
  onOpenChat: (payload: {
    skuCode: string;
    initialPrompt: string;
    autoSend?: boolean;
  }) => void;
}) {
  const [subTab, setSubTab] = useState<"products" | "public" | "ask" | "quality">("products");
  const [products, setProducts] = useState<ProductSummary[]>([]);
  const [quarantine, setQuarantine] = useState<QuarantineResp | null>(null);
  const [signals, setSignals] = useState<MarketSignalItem[]>([]);
  const [syncingPublic, setSyncingPublic] = useState(false);
  const [syncMsg, setSyncMsg] = useState("");
  const [customDomain, setCustomDomain] = useState("");
  const [customCat, setCustomCat] = useState("shapewear");
  const [categoryFilter, setCategoryFilter] = useState("");
  const [selectedSku, setSelectedSku] = useState<SkuOverview | null>(null);

  // Quick analytics ask (human-readable table output!)
  const [templateKey, setTemplateKey] = useState("top_pain_categories");
  const [windowDays, setWindowDays] = useState(30);
  const [askSkuCode, setAskSkuCode] = useState("SW-SHAPE-001");
  const [askRows, setAskRows] = useState<Array<Record<string, unknown>>>([]);
  const [error, setError] = useState("");

  const loadData = () => {
    const q = categoryFilter ? `?category=${categoryFilter}` : "";
    const sigQ = categoryFilter ? `?category=${categoryFilter}&limit=80` : "?limit=80";
    Promise.all([
      apiRequest<{ items: ProductSummary[] }>(`/api/products${q}`),
      apiRequest<QuarantineResp>("/api/etl/quarantine?limit=30"),
      apiRequest<{ items: MarketSignalItem[] }>(`/api/market-signals${sigQ}`),
    ])
      .then(([pRes, qRes, sRes]) => {
        setProducts(pRes.items);
        setQuarantine(qRes);
        setSignals(sRes.items || []);
      })
      .catch((e) => setError(e instanceof Error ? e.message : "加载商品数据失败"));
  };

  useEffect(() => {
    loadData();
  }, [categoryFilter]);

  const handleSyncPublic = async () => {
    try {
      setSyncingPublic(true);
      setError("");
      setSyncMsg("");
      const body = customDomain.trim()
        ? {
            sources: ["shopify_competitor"],
            custom_shopify_domain: customDomain.trim(),
            custom_category: customCat,
          }
        : {
            sources: ["shopify_competitor", "google_suggest", "google_news"],
            categories: categoryFilter
              ? [categoryFilter]
              : ["shapewear", "intimates", "jeans", "swimwear"],
          };
      const res = await apiRequest<{
        fetched: number;
        inserted: number;
        duplicates: number;
        duration_ms: number;
      }>("/api/market-signals/sync", {
        method: "POST",
        body: JSON.stringify(body),
      });
      setSyncMsg(
        `同步完成！本次拉取 ${res.fetched} 条欧美公域情报（新增入库 ${res.inserted} 条，去重跳过 ${res.duplicates} 条，耗时 ${(res.duration_ms / 1000).toFixed(1)}s），AI 对话与方案生成已自动接入这些最新公域数据。`
      );
      loadData();
    } catch (e) {
      setError(e instanceof Error ? e.message : "公域情报同步失败");
    } finally {
      setSyncingPublic(false);
    }
  };

  const openDrilldown = async (skuCode: string) => {
    try {
      const ov = await apiRequest<SkuOverview>(`/api/products/${skuCode}/overview?window_days=7`);
      setSelectedSku(ov);
    } catch (e) {
      setError(e instanceof Error ? e.message : "加载商品详情失败");
    }
  };

  const runAsk = async () => {
    try {
      setError("");
      const params =
        templateKey === "sku_daily_trend"
          ? { sku_code: askSkuCode, window_days: windowDays }
          : { window_days: windowDays, limit: 10 };
      const res = await apiRequest<{ items: Array<Record<string, unknown>> }>("/api/analytics/ask", {
        method: "POST",
        body: JSON.stringify({ template_key: templateKey, params }),
      });
      setAskRows(res.items || []);
    } catch (e) {
      setError(e instanceof Error ? e.message : "查询失败");
    }
  };

  return (
    <div className="max-w-6xl mx-auto space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold text-slate-900">商品与经营数据</h1>
          <p className="text-sm text-slate-500">
            统一查看全店女装的差评痛点、尺码库存健康度与广告回报，点击任意商品查看诊断详情
          </p>
        </div>
        <div className="inline-flex rounded-xl bg-white border border-slate-200 p-1 text-xs font-medium">
          <button
            onClick={() => setSubTab("products")}
            className={`px-3.5 py-1.5 rounded-lg ${
              subTab === "products" ? "bg-violet-600 text-white" : "text-slate-600"
            }`}
          >
            商品健康度 ({products.length})
          </button>
          <button
            onClick={() => setSubTab("public")}
            className={`px-3.5 py-1.5 rounded-lg ${
              subTab === "public" ? "bg-violet-600 text-white" : "text-slate-600"
            }`}
          >
            欧美公域情报 ({signals.length})
          </button>
          <button
            onClick={() => setSubTab("ask")}
            className={`px-3.5 py-1.5 rounded-lg ${
              subTab === "ask" ? "bg-violet-600 text-white" : "text-slate-600"
            }`}
          >
            快捷经营查数
          </button>
          <button
            onClick={() => setSubTab("quality")}
            className={`px-3.5 py-1.5 rounded-lg ${
              subTab === "quality" ? "bg-violet-600 text-white" : "text-slate-600"
            }`}
          >
            数据质检拦截
          </button>
        </div>
      </div>

      {error && (
        <div className="p-3 rounded-xl bg-rose-50 border border-rose-200 text-rose-700 text-sm">
          {error}
        </div>
      )}

      {subTab === "products" && (
        <>
          {/* Category Pills */}
          <div className="flex flex-wrap gap-2">
            {[
              { key: "", label: "全部品类" },
              { key: "shapewear", label: "塑身衣" },
              { key: "swimwear", label: "泳装" },
              { key: "jeans", label: "牛仔裤" },
              { key: "intimates", label: "内衣" },
            ].map((c) => (
              <button
                key={c.key}
                onClick={() => setCategoryFilter(c.key)}
                className={`px-3.5 py-1.5 rounded-full text-xs font-medium transition ${
                  categoryFilter === c.key
                    ? "bg-slate-900 text-white"
                    : "bg-white border border-slate-200 text-slate-600 hover:border-violet-300"
                }`}
              >
                {c.label}
              </button>
            ))}
          </div>

          {/* Product Health Table */}
          <div className="bg-white rounded-2xl border border-slate-200/80 shadow-sm overflow-hidden">
            <div className="overflow-x-auto">
              <table className="w-full text-sm text-left">
                <thead className="bg-slate-50/80 text-slate-500 text-xs">
                  <tr>
                    <th className="px-5 py-3.5 font-medium">商品</th>
                    <th className="px-4 py-3.5 font-medium">渠道 / 品类</th>
                    <th className="px-4 py-3.5 font-medium">近 7 天差评率</th>
                    <th className="px-4 py-3.5 font-medium">退货率</th>
                    <th className="px-4 py-3.5 font-medium">库存可售</th>
                    <th className="px-4 py-3.5 font-medium">广告回报 (ROAS)</th>
                    <th className="px-4 py-3.5 font-medium text-right">操作</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {products.map((p) => {
                    const isUrgent =
                      (p.metrics_7d.bad_review_rate_7d_pct ?? 0) >= 35 ||
                      (p.metrics_7d.roas_7d !== null && p.metrics_7d.roas_7d < 1.2);
                    return (
                      <tr
                        key={p.sku_id}
                        onClick={() => openDrilldown(p.sku_code)}
                        className="hover:bg-violet-50/40 cursor-pointer transition"
                      >
                        <td className="px-5 py-3.5">
                          <div className="flex items-center gap-2">
                            <span className="font-semibold text-slate-900">{p.sku_code}</span>
                            {isUrgent ? (
                              <span className="px-2 py-0.5 rounded-full bg-rose-100 text-rose-700 text-[11px] font-medium">
                                急需处理
                              </span>
                            ) : p.metrics_7d.bad_review_rate_7d_pct === null ? (
                              <span className="px-2 py-0.5 rounded-full bg-amber-50 text-amber-700 text-[11px]">
                                样本较少
                              </span>
                            ) : (
                              <span className="px-2 py-0.5 rounded-full bg-emerald-50 text-emerald-700 text-[11px]">
                                表现健康
                              </span>
                            )}
                          </div>
                          <div className="text-xs text-slate-500 mt-0.5 line-clamp-1">{p.title}</div>
                        </td>
                        <td className="px-4 py-3.5 text-xs">
                          <div className="text-slate-700">
                            {STORE_LABELS[p.store_code] || p.store_code}
                          </div>
                          <div className="text-slate-400">
                            {CAT_LABELS[p.category] || p.category}
                          </div>
                        </td>
                        <td className="px-4 py-3.5 text-xs">
                          {p.metrics_7d.bad_review_rate_7d_pct !== null ? (
                            <span
                              className={
                                p.metrics_7d.bad_review_rate_7d_pct >= 35
                                  ? "text-rose-600 font-bold"
                                  : "text-slate-700"
                              }
                            >
                              {p.metrics_7d.bad_review_rate_7d_pct}%
                            </span>
                          ) : (
                            <span className="text-slate-400">暂不统计</span>
                          )}
                        </td>
                        <td className="px-4 py-3.5 text-xs text-slate-700">
                          {p.metrics_7d.return_rate_7d_pct !== null
                            ? `${p.metrics_7d.return_rate_7d_pct}%`
                            : "-"}
                        </td>
                        <td className="px-4 py-3.5 text-xs">
                          <span className="font-medium text-slate-800">{p.stock_qty} 件</span>
                          <span className="text-slate-400 ml-1">
                            ({p.metrics_7d.days_of_supply ?? "-"} 天)
                          </span>
                        </td>
                        <td className="px-4 py-3.5 text-xs">
                          {p.metrics_7d.roas_7d !== null ? (
                            <span
                              className={
                                p.metrics_7d.roas_7d < 1.2
                                  ? "text-rose-600 font-bold"
                                  : "text-emerald-700 font-semibold"
                              }
                            >
                              {p.metrics_7d.roas_7d}x
                            </span>
                          ) : (
                            "-"
                          )}
                        </td>
                        <td
                          className="px-4 py-3.5 text-right"
                          onClick={(e) => {
                            e.stopPropagation();
                            onDiagnoseSku(p.sku_code);
                          }}
                        >
                          <button className="inline-flex items-center gap-1 px-3 py-1.5 rounded-lg bg-violet-50 text-violet-700 text-xs font-medium hover:bg-violet-100">
                            <Sparkles className="w-3.5 h-3.5" />
                            AI 诊断
                          </button>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          </div>

          {/* Visual 3-Domain Product Detail Drawer */}
          {selectedSku && (
            <div className="bg-white rounded-2xl border border-violet-200 shadow-md p-6 space-y-5">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div>
                  <h3 className="font-bold text-base text-slate-900">
                    {selectedSku.product.sku_code} · {selectedSku.product.title}
                  </h3>
                  <p className="text-xs text-slate-500">近 7 天评论痛点、尺码库存与广告联动视图</p>
                </div>
                <div className="flex items-center gap-2">
                  <button
                    onClick={() => onDiagnoseSku(selectedSku.product.sku_code)}
                    className="inline-flex items-center gap-1.5 px-3.5 py-1.5 rounded-xl bg-violet-600 text-white text-xs font-semibold hover:bg-violet-700"
                  >
                    <Sparkles className="w-3.5 h-3.5" />
                    一键生成整改方案
                  </button>
                  <button
                    onClick={() => setSelectedSku(null)}
                    className="px-3 py-1.5 rounded-xl text-xs text-slate-500 hover:bg-slate-100"
                  >
                    收起
                  </button>
                </div>
              </div>

              <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
                <div className="p-4 rounded-xl bg-slate-50 space-y-2.5">
                  <div className="text-xs font-bold text-slate-700">买家差评痛点</div>
                  {selectedSku.reviews_pain_points.insufficient_evidence ? (
                    <div className="p-3 rounded-lg bg-amber-50 border border-amber-200 text-xs text-amber-800">
                      近期仅 {selectedSku.reviews_pain_points.sample_count} 条评论（不足 5 条），按数据纪律暂不输出统计占比。
                    </div>
                  ) : (
                    <div className="space-y-2">
                      {selectedSku.reviews_pain_points.top_pain_points.map((pp) => (
                        <div key={pp.pain_point} className="space-y-1">
                          <div className="flex justify-between text-xs">
                            <span className="text-slate-700">
                              {PAIN_LABELS[pp.pain_point] || pp.pain_point}
                            </span>
                            <span className="font-semibold text-rose-600">
                              {pp.count} 条 ({pp.share_pct}%)
                            </span>
                          </div>
                          <div className="h-1.5 bg-slate-200 rounded-full overflow-hidden">
                            <div
                              className="h-full bg-rose-500 rounded-full"
                              style={{ width: `${Math.min(100, pp.share_pct || 0)}%` }}
                            />
                          </div>
                        </div>
                      ))}
                    </div>
                  )}
                </div>

                <div className="p-4 rounded-xl bg-slate-50 space-y-2.5">
                  <div className="text-xs font-bold text-slate-700">各尺码库存水位</div>
                  <div className="text-xs text-slate-500">
                    总库存 <strong className="text-slate-900">{selectedSku.inventory.stock_qty}</strong> 件 · 预计可售{" "}
                    <strong className="text-slate-900">
                      {selectedSku.inventory.days_of_supply ?? "-"}
                    </strong>{" "}
                    天
                  </div>
                  <div className="flex flex-wrap gap-2">
                    {Object.entries(selectedSku.inventory.size_stock_json).map(([sz, qty]) => {
                      const low = qty <= 5;
                      return (
                        <div
                          key={sz}
                          className={`px-2.5 py-1.5 rounded-lg border text-xs ${
                            low
                              ? "bg-rose-50 border-rose-200 text-rose-700 font-semibold"
                              : "bg-white border-slate-200 text-slate-700"
                          }`}
                        >
                          {sz}: {qty}件 {low ? "⚠" : ""}
                        </div>
                      );
                    })}
                  </div>
                </div>

                <div className="p-4 rounded-xl bg-slate-50 space-y-2.5">
                  <div className="text-xs font-bold text-slate-700">近 7 天广告投放</div>
                  <div className="space-y-2">
                    {selectedSku.ads_campaigns.map((c, idx) => (
                      <div
                        key={idx}
                        className="p-2.5 rounded-lg bg-white border border-slate-200 flex items-center justify-between text-xs"
                      >
                        <div>
                          <div className="font-medium text-slate-800">{c.ad_platform}</div>
                          <div className="text-slate-400">花费 ${c.spend_usd}</div>
                        </div>
                        <span
                          className={`px-2 py-0.5 rounded-full font-semibold ${
                            c.roas !== null && c.roas < 1.2
                              ? "bg-rose-100 text-rose-700"
                              : "bg-emerald-100 text-emerald-700"
                          }`}
                        >
                          ROAS {c.roas ?? "-"}x
                        </span>
                      </div>
                    ))}
                  </div>
                </div>
              </div>

              {/* Private vs Public Price-Band Comparison Bar */}
              {selectedSku.public_price_benchmark && (
                <div className="p-4 rounded-xl bg-gradient-to-r from-violet-50/70 via-white to-emerald-50/60 border border-violet-100 space-y-3">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="flex items-center gap-2 text-xs font-bold text-slate-800">
                      <Globe className="w-4 h-4 text-violet-600" />
                      私域售价 vs 欧美公域竞品价格带（基于 {selectedSku.public_price_benchmark.sample_count} 条同品类竞品）
                      <span className="px-2 py-0.5 rounded-full bg-emerald-100 text-emerald-800 font-semibold">
                        {selectedSku.public_price_benchmark.position_label}
                      </span>
                    </div>
                    <button
                      onClick={() => {
                        const pb = selectedSku.public_price_benchmark!;
                        onOpenChat({
                          skuCode: selectedSku.product.sku_code,
                          initialPrompt: `结合欧美同品类竞品价格带（最低 $${pb.min_price_usd} / 均价 $${pb.avg_price_usd} / 最高 $${pb.max_price_usd}），我方当前售价 $${pb.our_price_usd} 处于「${pb.position_label}」。请为 ${selectedSku.product.sku_code} 制定差异化定价话术、英文 Listing 卖点升级建议和广告主打切入点。`,
                          autoSend: false,
                        });
                      }}
                      className="text-xs font-semibold text-violet-700 hover:underline"
                    >
                      基于价格带生成差异化卖点 →
                    </button>
                  </div>

                  <div className="space-y-1.5">
                    <div className="relative h-3 rounded-full bg-gradient-to-r from-emerald-200 via-violet-200 to-amber-200">
                      <div
                        className="absolute top-1/2 -translate-y-1/2 -translate-x-1/2 w-4 h-4 rounded-full bg-violet-700 border-2 border-white shadow"
                        style={{
                          left: `${Math.max(4, Math.min(96, selectedSku.public_price_benchmark.position_pct))}%`,
                        }}
                        title={`我方售价 $${selectedSku.public_price_benchmark.our_price_usd}`}
                      />
                    </div>
                    <div className="flex justify-between text-[11px] text-slate-500">
                      <span>竞品最低 ${selectedSku.public_price_benchmark.min_price_usd}</span>
                      <span>
                        我方售价{" "}
                        <strong className="text-violet-700">
                          ${selectedSku.public_price_benchmark.our_price_usd}
                        </strong>{" "}
                        · 竞品均价 ${selectedSku.public_price_benchmark.avg_price_usd}
                      </span>
                      <span>竞品最高 ${selectedSku.public_price_benchmark.max_price_usd}</span>
                    </div>
                  </div>
                </div>
              )}
            </div>
          )}
        </>
      )}

      {subTab === "public" && (
        <div className="space-y-4">
          <div className="bg-white rounded-2xl border border-slate-200/80 shadow-sm p-5 space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div>
                <h2 className="text-sm font-bold text-slate-900 flex items-center gap-2">
                  <Globe className="w-4 h-4 text-violet-600" />
                  欧美公域数据中心（竞品独立站定价 + Google 搜索需求 + 欧美市场趋势）
                </h2>
                <p className="text-xs text-slate-500 mt-0.5">
                  实时拉取 Popilush、Knix、Good American、Andie Swim 公开在售商品价格带、Google 美国站搜索热词及欧美时尚动态，自动赋能 AI 选品与 Listing 对比
                </p>
              </div>
              <button
                disabled={syncingPublic}
                onClick={() => void handleSyncPublic()}
                className="inline-flex items-center gap-1.5 px-4 py-2 rounded-xl bg-gradient-to-r from-violet-600 to-fuchsia-600 text-white text-xs font-semibold hover:opacity-95 disabled:opacity-50 shadow-sm"
              >
                <RefreshCw className={`w-3.5 h-3.5 ${syncingPublic ? "animate-spin" : ""}`} />
                {syncingPublic ? "正在拉取公域数据..." : "一键同步实时公域情报"}
              </button>
            </div>

            <div className="flex flex-wrap items-center gap-2 pt-3 border-t border-slate-100 text-xs">
              <span className="text-slate-500">或指定抓某个竞品独立站：</span>
              <input
                value={customDomain}
                onChange={(e) => setCustomDomain(e.target.value)}
                placeholder="例如 popilush.com / knix.com（留空则同步全部默认公域源）"
                className="border border-slate-200 rounded-lg px-3 py-1.5 w-72 focus:outline-none focus:border-violet-400"
              />
              <select
                value={customCat}
                onChange={(e) => setCustomCat(e.target.value)}
                className="border border-slate-200 rounded-lg px-2.5 py-1.5 bg-slate-50"
              >
                <option value="shapewear">塑身衣</option>
                <option value="intimates">内衣</option>
                <option value="jeans">牛仔裤</option>
                <option value="swimwear">泳装</option>
              </select>
            </div>

            {syncMsg && (
              <div className="p-3 rounded-xl bg-emerald-50 border border-emerald-200 text-emerald-800 text-xs">
                {syncMsg}
              </div>
            )}
          </div>

          <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
            {signals.map((sig) => (
              <div
                key={sig.id}
                className="bg-white rounded-2xl border border-slate-200/80 p-4 space-y-2 hover:border-violet-200 transition"
              >
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex items-center gap-1.5">
                    <span className="px-2 py-0.5 rounded-full bg-violet-50 text-violet-700 text-[11px] font-medium">
                      {CAT_LABELS[sig.category] || sig.category}
                    </span>
                    <span
                      className={`px-2 py-0.5 rounded-full text-[11px] font-medium ${
                        sig.data_origin === "live_api"
                          ? "bg-emerald-50 text-emerald-700"
                          : "bg-slate-100 text-slate-500"
                      }`}
                    >
                      {sig.data_origin === "live_api" ? "实时公域" : "演示信号"}
                    </span>
                  </div>
                  {sig.competitor_price_usd !== null && (
                    <span className="px-2.5 py-0.5 rounded-lg bg-amber-50 text-amber-800 text-xs font-bold">
                      竞品价 ${sig.competitor_price_usd}
                    </span>
                  )}
                </div>
                <div className="font-semibold text-sm text-slate-900 line-clamp-1">
                  {sig.keyword_or_topic}
                </div>
                <p className="text-xs text-slate-600 leading-relaxed line-clamp-3">
                  {sig.summary_text}
                </p>
                <div className="flex flex-wrap items-center justify-between gap-2 pt-2 border-t border-slate-100 text-[11px] text-slate-400">
                  <span>抓取日期：{sig.observed_date}</span>
                  <div className="flex items-center gap-3">
                    {sig.source_url && (
                      <a
                        href={sig.source_url}
                        target="_blank"
                        rel="noreferrer"
                        className="inline-flex items-center gap-1 text-slate-500 hover:text-slate-800"
                      >
                        查看来源
                        <ExternalLink className="w-3 h-3" />
                      </a>
                    )}
                    <button
                      onClick={() => {
                        const matchedSku =
                          products.find((p) => p.category === sig.category)?.sku_code ||
                          DEFAULT_SKU_BY_CAT[sig.category] ||
                          "SW-SHAPE-001";
                        onOpenChat({
                          skuCode: matchedSku,
                          initialPrompt: `参考这条最新欧美公域情报：\n【${sig.keyword_or_topic}】${sig.summary_text}\n\n请结合我家同品类商品 ${matchedSku} 的真实评论痛点、尺码库存和当前定价，输出可直接落地的差异化英文商品页卖点、TikTok 短视频切入点或主图生图建议。`,
                          autoSend: false,
                        });
                      }}
                      className="inline-flex items-center gap-1 text-violet-700 hover:text-fuchsia-600 font-semibold"
                    >
                      <Sparkles className="w-3 h-3" />
                      拿来优化我家商品 →
                    </button>
                  </div>
                </div>
              </div>
            ))}
          </div>
        </div>
      )}

      {subTab === "ask" && (
        <div className="bg-white rounded-2xl border border-slate-200/80 shadow-sm p-6 space-y-5">
          <div className="grid grid-cols-1 md:grid-cols-4 gap-3">
            <select
              value={templateKey}
              onChange={(e) => setTemplateKey(e.target.value)}
              className="border border-slate-200 rounded-xl px-3 py-2 text-sm"
            >
              <option value="top_pain_categories">各品类高频差评痛点排行</option>
              <option value="sku_bad_review_ranking">高差评率商品排行</option>
              <option value="sku_daily_trend">单个商品每日订单与广告趋势</option>
            </select>
            <select
              value={windowDays}
              onChange={(e) => setWindowDays(Number(e.target.value))}
              className="border border-slate-200 rounded-xl px-3 py-2 text-sm"
            >
              <option value={7}>最近 7 天</option>
              <option value={14}>最近 14 天</option>
              <option value={30}>最近 30 天</option>
            </select>
            {templateKey === "sku_daily_trend" && (
              <input
                value={askSkuCode}
                onChange={(e) => setAskSkuCode(e.target.value)}
                className="border border-slate-200 rounded-xl px-3 py-2 text-sm"
                placeholder="输入商品编码"
              />
            )}
            <button
              onClick={runAsk}
              className="inline-flex items-center justify-center gap-1.5 px-4 py-2 rounded-xl bg-violet-600 text-white text-sm font-semibold hover:bg-violet-700"
            >
              <Search className="w-4 h-4" />
              立即查询
            </button>
          </div>

          {askRows.length > 0 && (
            <div className="overflow-x-auto border rounded-xl">
              <table className="w-full text-xs text-left">
                <thead className="bg-slate-50 text-slate-600">
                  <tr>
                    {Object.keys(askRows[0]).map((k) => (
                      <th key={k} className="px-4 py-2.5 font-semibold">
                        {k}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody className="divide-y">
                  {askRows.map((row, idx) => (
                    <tr key={idx}>
                      {Object.values(row).map((v, cIdx) => (
                        <td key={cIdx} className="px-4 py-2.5 text-slate-700">
                          {v === null || v === undefined ? "-" : String(v)}
                        </td>
                      ))}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      )}

      {subTab === "quality" && (
        <div className="bg-white rounded-2xl border border-slate-200/80 shadow-sm p-6 space-y-4">
          <div className="flex items-center gap-2 text-sm font-bold text-slate-900">
            <ShieldAlert className="w-4 h-4 text-rose-500" />
            已自动拦截的异常脏数据统计（防止污染分析结论）
          </div>
          <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
            {quarantine &&
              Object.entries(quarantine.by_reason).map(([reason, count]) => (
                <div key={reason} className="p-3.5 rounded-xl bg-slate-50 border border-slate-100">
                  <div className="text-xs text-slate-500">{REASON_LABELS[reason] || reason}</div>
                  <div className="text-xl font-bold text-slate-900 mt-1">{count} 条</div>
                </div>
              ))}
          </div>
          <div className="text-xs text-emerald-700 bg-emerald-50 border border-emerald-100 p-3 rounded-xl flex items-center gap-2">
            <CheckCircle2 className="w-4 h-4 shrink-0" />
            所有重复、乱码、非法评分及负数记录均已自动隔离，不会混入商品统计与 AI 诊断。
          </div>
        </div>
      )}
    </div>
  );
}
