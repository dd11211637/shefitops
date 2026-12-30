import { useEffect, useState } from "react";
import { Database, Filter, Layers, Search, ShieldAlert } from "lucide-react";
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

interface EtlBatchRow {
  id: number;
  batch_uid: string;
  data_domain: string;
  total_rows: number;
  inserted_rows: number;
  duplicate_rows: number;
  quarantined_rows: number;
  status: string;
  duration_ms: number;
}

interface QuarantineResp {
  by_reason: Record<string, number>;
  reviews_quarantine: Array<{
    id: number;
    batch_id: number;
    reject_reason: string;
    detail: string;
    raw_payload_json: Record<string, unknown>;
  }>;
}

interface SkuOverview {
  product: Record<string, unknown>;
  metrics_summary_7d: Record<string, unknown>;
  reviews_pain_points: {
    sample_count: number;
    insufficient_evidence: boolean;
    bad_review_rate_pct: number | null;
    top_pain_points: Array<{
      pain_point: string;
      count: number;
      share_pct: number | null;
      evidence_review_ids: string[];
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
    campaign_id: string;
    spend_usd: number;
    roas: number | null;
    ctr_pct: number | null;
    data_origin: string;
  }>;
}

function OriginBadge({ origin }: { origin: string }) {
  const styles: Record<string, string> = {
    public_slice: "bg-emerald-100 text-emerald-800 border-emerald-200",
    synthetic_demo: "bg-amber-100 text-amber-800 border-amber-200",
    live_api: "bg-blue-100 text-blue-800 border-blue-200",
  };
  return (
    <span
      className={`inline-flex items-center px-2 py-0.5 text-xs font-medium rounded-full border ${
        styles[origin] || "bg-slate-100 text-slate-700"
      }`}
    >
      {origin}
    </span>
  );
}

export default function DataPage() {
  const [products, setProducts] = useState<ProductSummary[]>([]);
  const [batches, setBatches] = useState<EtlBatchRow[]>([]);
  const [quarantine, setQuarantine] = useState<QuarantineResp | null>(null);
  const [categoryFilter, setCategoryFilter] = useState<string>("");
  const [selectedSku, setSelectedSku] = useState<SkuOverview | null>(null);

  // Whitelisted Analytics Ask state
  const [askOpen, setAskOpen] = useState(false);
  const [templateKey, setTemplateKey] = useState("top_pain_categories");
  const [windowDays, setWindowDays] = useState(30);
  const [askSkuCode, setAskSkuCode] = useState("SW-SHAPE-001");
  const [askResult, setAskResult] = useState<Record<string, unknown> | null>(null);
  const [error, setError] = useState<string>("");

  const loadData = async () => {
    try {
      setError("");
      const q = categoryFilter ? `?category=${categoryFilter}` : "";
      const [prodRes, batchRes, quarRes] = await Promise.all([
        apiRequest<{ items: ProductSummary[] }>(`/api/products${q}`),
        apiRequest<{ items: EtlBatchRow[] }>("/api/etl/batches?limit=12"),
        apiRequest<QuarantineResp>("/api/etl/quarantine?limit=30"),
      ]);
      setProducts(prodRes.items);
      setBatches(batchRes.items);
      setQuarantine(quarRes);
    } catch (e) {
      setError(e instanceof Error ? e.message : "加载数据失败");
    }
  };

  useEffect(() => {
    void loadData();
  }, [categoryFilter]);

  const openSkuDrilldown = async (skuCode: string) => {
    try {
      const ov = await apiRequest<SkuOverview>(`/api/products/${skuCode}/overview?window_days=7`);
      setSelectedSku(ov);
    } catch (e) {
      setError(e instanceof Error ? e.message : "加载 SKU 详情失败");
    }
  };

  const runWhitelistedAsk = async () => {
    try {
      setError("");
      const params: Record<string, unknown> =
        templateKey === "sku_daily_trend"
          ? { sku_code: askSkuCode, window_days: windowDays }
          : { window_days: windowDays, limit: 10 };
      const res = await apiRequest<Record<string, unknown>>("/api/analytics/ask", {
        method: "POST",
        body: JSON.stringify({ template_key: templateKey, params }),
      });
      setAskResult(res);
    } catch (e) {
      setError(e instanceof Error ? e.message : "问数查询失败");
    }
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-xl font-bold text-slate-900">01 数据层 · 三类业务数据与四步管道</h2>
          <p className="text-sm text-slate-500">
            统一接入 → 清洗哈希去重与隔离 → 统一口径视图 → SKU/店铺/广告三域联查
          </p>
        </div>
        <button
          onClick={() => setAskOpen((v) => !v)}
          className="inline-flex items-center gap-2 px-4 py-2 rounded-lg bg-brand-600 text-white text-sm font-medium hover:bg-brand-700"
        >
          <Search className="w-4 h-4" />
          受控白名单经营问数
        </button>
      </div>

      {error && (
        <div className="p-3 rounded-lg bg-red-50 border border-red-200 text-red-700 text-sm">
          {error}
        </div>
      )}

      {/* Three Data Domain Overview Cards */}
      <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
        <div className="bg-white p-4 rounded-xl border border-slate-200 shadow-sm">
          <div className="flex items-center justify-between mb-2">
            <span className="text-sm font-semibold text-slate-700 flex items-center gap-1.5">
              <Database className="w-4 h-4 text-emerald-600" />
              01 公共数据源（评论 + 市场信号）
            </span>
            <OriginBadge origin="public_slice" />
          </div>
          <p className="text-xs text-slate-500">
            真实女装评论切片（Kaggle/HF 镜像）+ 市场趋势/社媒热词信号（synthetic_demo）
          </p>
        </div>
        <div className="bg-white p-4 rounded-xl border border-slate-200 shadow-sm">
          <div className="flex items-center justify-between mb-2">
            <span className="text-sm font-semibold text-slate-700 flex items-center gap-1.5">
              <Layers className="w-4 h-4 text-amber-600" />
              02 销售平台数据（Shopify / Amazon）
            </span>
            <OriginBadge origin="synthetic_demo" />
          </div>
          <p className="text-xs text-slate-500">
            近 30 天订单、退货率、尺码级库存与可售天数（受店铺隔离保护）
          </p>
        </div>
        <div className="bg-white p-4 rounded-xl border border-slate-200 shadow-sm">
          <div className="flex items-center justify-between mb-2">
            <span className="text-sm font-semibold text-slate-700 flex items-center gap-1.5">
              <ShieldAlert className="w-4 h-4 text-rose-600" />
              03 营销平台数据 & 脏数据隔离区
            </span>
            <OriginBadge origin="synthetic_demo" />
          </div>
          <p className="text-xs text-slate-500">
            Meta / TikTok / Amazon Ads 花费与 ROAS；脏数据按 8 种 reject_reason 隔离
          </p>
        </div>
      </div>

      {/* Controlled Whitelist Analytics Drawer */}
      {askOpen && (
        <div className="bg-white p-5 rounded-xl border border-brand-200 shadow-sm space-y-4">
          <div className="flex items-center justify-between">
            <h3 className="font-semibold text-slate-800">受控白名单经营问数（严禁自由 SQL）</h3>
            <span className="text-xs px-2 py-0.5 rounded bg-slate-100 text-slate-600">
              模板白名单 + 强制店铺隔离
            </span>
          </div>
          <div className="grid grid-cols-1 md:grid-cols-4 gap-3">
            <select
              value={templateKey}
              onChange={(e) => setTemplateKey(e.target.value)}
              className="border rounded-lg px-3 py-2 text-sm"
            >
              <option value="top_pain_categories">top_pain_categories（品类痛点排行）</option>
              <option value="sku_bad_review_ranking">sku_bad_review_ranking（SKU 差评排行）</option>
              <option value="sku_daily_trend">sku_daily_trend（单 SKU 每日趋势）</option>
            </select>
            <input
              type="number"
              min={7}
              max={90}
              value={windowDays}
              onChange={(e) => setWindowDays(Number(e.target.value))}
              className="border rounded-lg px-3 py-2 text-sm"
              placeholder="窗口天数 (7..90)"
            />
            {templateKey === "sku_daily_trend" && (
              <input
                value={askSkuCode}
                onChange={(e) => setAskSkuCode(e.target.value)}
                className="border rounded-lg px-3 py-2 text-sm"
                placeholder="SKU 编码"
              />
            )}
            <button
              onClick={runWhitelistedAsk}
              className="px-4 py-2 rounded-lg bg-slate-900 text-white text-sm font-medium hover:bg-slate-800"
            >
              执行模板查询
            </button>
          </div>
          {askResult && (
            <pre className="bg-slate-900 text-slate-100 p-3 rounded-lg text-xs overflow-x-auto max-h-60">
              {JSON.stringify(askResult, null, 2)}
            </pre>
          )}
        </div>
      )}

      {/* SKU 3-Domain Table */}
      <div className="bg-white rounded-xl border border-slate-200 shadow-sm overflow-hidden">
        <div className="p-4 border-b border-slate-200 flex flex-wrap items-center justify-between gap-2">
          <h3 className="font-semibold text-slate-800 flex items-center gap-2">
            <Filter className="w-4 h-4 text-slate-500" />
            SKU / 店铺 / 广告三域联查（点击行钻取）
          </h3>
          <select
            value={categoryFilter}
            onChange={(e) => setCategoryFilter(e.target.value)}
            className="border rounded-lg px-3 py-1.5 text-sm"
          >
            <option value="">全部品类</option>
            <option value="shapewear">shapewear（塑身衣）</option>
            <option value="swimwear">swimwear（泳装）</option>
            <option value="jeans">jeans（牛仔）</option>
            <option value="intimates">intimates（内衣）</option>
          </select>
        </div>
        <div className="overflow-x-auto">
          <table className="w-full text-sm text-left">
            <thead className="bg-slate-50 text-slate-600 text-xs uppercase">
              <tr>
                <th className="px-4 py-3">SKU</th>
                <th className="px-4 py-3">店铺 / 品类</th>
                <th className="px-4 py-3">近7天差评率</th>
                <th className="px-4 py-3">退货率</th>
                <th className="px-4 py-3">库存 / 可售天数</th>
                <th className="px-4 py-3">近7天 ROAS</th>
                <th className="px-4 py-3">来源角标</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {products.map((p) => (
                <tr
                  key={p.sku_id}
                  onClick={() => openSkuDrilldown(p.sku_code)}
                  className="hover:bg-slate-50 cursor-pointer"
                >
                  <td className="px-4 py-3 font-mono font-medium text-brand-700">{p.sku_code}</td>
                  <td className="px-4 py-3">
                    <div className="font-medium text-slate-800">{p.store_code}</div>
                    <div className="text-xs text-slate-500">{p.category}</div>
                  </td>
                  <td className="px-4 py-3">
                    {p.metrics_7d.bad_review_rate_7d_pct !== null ? (
                      <span
                        className={
                          p.metrics_7d.bad_review_rate_7d_pct >= 35
                            ? "text-rose-600 font-semibold"
                            : "text-slate-700"
                        }
                      >
                        {p.metrics_7d.bad_review_rate_7d_pct}% ({p.metrics_7d.reviews_7d}评)
                      </span>
                    ) : (
                      <span className="text-slate-400">样本不足</span>
                    )}
                  </td>
                  <td className="px-4 py-3">
                    {p.metrics_7d.return_rate_7d_pct !== null
                      ? `${p.metrics_7d.return_rate_7d_pct}%`
                      : "-"}
                  </td>
                  <td className="px-4 py-3">
                    <span className="font-medium">{p.stock_qty}</span>
                    <span className="text-xs text-slate-500 ml-1">
                      ({p.metrics_7d.days_of_supply ?? "-"}d · {p.inventory_risk_level})
                    </span>
                  </td>
                  <td className="px-4 py-3">
                    {p.metrics_7d.roas_7d !== null ? (
                      <span
                        className={
                          p.metrics_7d.roas_7d < 1.2
                            ? "text-rose-600 font-semibold"
                            : "text-emerald-700 font-medium"
                        }
                      >
                        {p.metrics_7d.roas_7d}x
                      </span>
                    ) : (
                      "-"
                    )}
                  </td>
                  <td className="px-4 py-3">
                    <OriginBadge origin={p.data_origin} />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>

      {/* Selected SKU 3-Domain Drilldown */}
      {selectedSku && (
        <div className="bg-white p-5 rounded-xl border border-slate-200 shadow-sm space-y-4">
          <div className="flex items-center justify-between">
            <h3 className="font-semibold text-slate-900">
              SKU 三域关联详情：{String(selectedSku.product.sku_code)}
            </h3>
            <button
              onClick={() => setSelectedSku(null)}
              className="text-xs text-slate-500 hover:text-slate-800"
            >
              关闭
            </button>
          </div>
          <div className="grid grid-cols-1 md:grid-cols-3 gap-4 text-sm">
            <div className="p-3 rounded-lg bg-slate-50 border">
              <div className="font-medium mb-2">评论痛点（7d）</div>
              {selectedSku.reviews_pain_points.insufficient_evidence ? (
                <span className="text-xs px-2 py-1 rounded bg-amber-100 text-amber-800">
                  INSUFFICIENT_DATA（样本数 {selectedSku.reviews_pain_points.sample_count} &lt; 5）
                </span>
              ) : (
                <ul className="space-y-1 text-xs">
                  {selectedSku.reviews_pain_points.top_pain_points.map((pp) => (
                    <li key={pp.pain_point} className="flex justify-between">
                      <span>{pp.pain_point}</span>
                      <span className="font-semibold">
                        {pp.count} ({pp.share_pct}%)
                      </span>
                    </li>
                  ))}
                </ul>
              )}
            </div>
            <div className="p-3 rounded-lg bg-slate-50 border">
              <div className="font-medium mb-2">尺码库存与风险</div>
              <div className="text-xs space-y-1">
                <div>总库存：{selectedSku.inventory.stock_qty}</div>
                <div>可售天数：{selectedSku.inventory.days_of_supply ?? "无近期销量"}</div>
                <div>风险等级：{selectedSku.inventory.inventory_risk_level}</div>
                <div>尺码分布：{JSON.stringify(selectedSku.inventory.size_stock_json)}</div>
              </div>
            </div>
            <div className="p-3 rounded-lg bg-slate-50 border">
              <div className="font-medium mb-2">广告投放（7d）</div>
              <ul className="space-y-1 text-xs">
                {selectedSku.ads_campaigns.map((c) => (
                  <li key={c.campaign_id} className="flex justify-between">
                    <span>
                      {c.ad_platform} · {c.campaign_id}
                    </span>
                    <span className={c.roas !== null && c.roas < 1.2 ? "text-rose-600 font-semibold" : ""}>
                      ${c.spend_usd} / ROAS {c.roas ?? "-"}
                    </span>
                  </li>
                ))}
              </ul>
            </div>
          </div>
        </div>
      )}

      {/* Quarantine & ETL Batches */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
        <div className="bg-white p-4 rounded-xl border border-slate-200 shadow-sm">
          <h3 className="font-semibold text-slate-800 mb-3">脏数据隔离区原因分布</h3>
          <div className="flex flex-wrap gap-2 mb-3">
            {quarantine &&
              Object.entries(quarantine.by_reason).map(([reason, count]) => (
                <span
                  key={reason}
                  className="px-2.5 py-1 rounded-md bg-rose-50 text-rose-700 border border-rose-200 text-xs font-mono"
                >
                  {reason}: {count}
                </span>
              ))}
          </div>
          <div className="max-h-48 overflow-y-auto text-xs space-y-1.5">
            {quarantine?.reviews_quarantine.slice(0, 8).map((q) => (
              <div key={q.id} className="p-2 rounded bg-slate-50 border border-slate-100">
                <span className="font-mono font-semibold text-rose-700">{q.reject_reason}</span>
                <span className="text-slate-600 ml-2">{q.detail}</span>
              </div>
            ))}
          </div>
        </div>

        <div className="bg-white p-4 rounded-xl border border-slate-200 shadow-sm">
          <h3 className="font-semibold text-slate-800 mb-3">最近 ETL 批次记录</h3>
          <div className="max-h-56 overflow-y-auto">
            <table className="w-full text-xs text-left">
              <thead className="text-slate-500 border-b">
                <tr>
                  <th className="py-1.5">域</th>
                  <th className="py-1.5">总计 / 新增 / 重复 / 隔离</th>
                  <th className="py-1.5">状态</th>
                </tr>
              </thead>
              <tbody className="divide-y">
                {batches.map((b) => (
                  <tr key={b.id}>
                    <td className="py-1.5 font-mono">{b.data_domain}</td>
                    <td className="py-1.5">
                      {b.total_rows} / <span className="text-emerald-700">{b.inserted_rows}</span> /{" "}
                      {b.duplicate_rows} / <span className="text-rose-600">{b.quarantined_rows}</span>
                    </td>
                    <td className="py-1.5">{b.status}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      </div>
    </div>
  );
}
