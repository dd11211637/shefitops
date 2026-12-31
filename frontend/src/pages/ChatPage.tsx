import { useEffect, useRef, useState } from "react";
import {
  AlertTriangle,
  Database,
  Download,
  Image as ImageIcon,
  Loader2,
  Send,
  Sparkles,
  Trash2,
  Wand2,
} from "lucide-react";
import { apiRequest } from "../api/client";
import type { PendingChat } from "../App";

interface QuickSku {
  sku_code: string;
  title: string;
  category: string;
  stock_qty: number;
  metrics_7d: {
    bad_review_rate_7d_pct: number | null;
    roas_7d: number | null;
  };
}

interface ChatResponse {
  reply: string;
  model: string;
  cost_usd: number;
  latency_ms: number;
  compliance_warnings: Array<{ rule_code: string; severity: string; description: string }>;
  sku_context: {
    sku_code: string;
    title: string;
    category: string;
    bad_review_rate_7d_pct: number | null;
    roas_7d: number | null;
    sample_count: number;
    stock_qty: number;
    data_origin: string;
  };
}

interface ImageResponse {
  image_data_url: string;
  provider: string;
  model: string;
  prompt_used: string;
  file_name: string;
  latency_ms: number;
  fallback_note: string | null;
}

interface MessageItem {
  id: string;
  role: "user" | "assistant";
  content: string;
  image?: ImageResponse;
  meta?: {
    model: string;
    latency_ms: number;
    sku_code: string;
    sample_count?: number;
    roas_7d?: number | null;
    warnings?: Array<{ rule_code: string; severity: string; description: string }>;
  };
}

interface ChatPageProps {
  pendingChat: PendingChat | null;
  onLaunchFullPlan: (payload: {
    skuCode: string;
    mode: "new_launch" | "patrol_partial";
    goalText: string;
  }) => void;
}

const STARTERS = [
  {
    label: "诊断近期差评并给整改动作",
    type: "chat" as const,
    prompt: "基于这款商品的真实评论数据，按情感强度拆解前 3 个核心差评痛点，并给出可直接落地的英文商品页与尺码表修改建议。",
  },
  {
    label: "写 15 秒 TikTok 带货口播",
    type: "chat" as const,
    prompt: "围绕这款商品的核心卖点和真实痛点，写一份 15 秒欧美 TikTok 带货分镜与英文口播脚本（严格规避医疗/减肥违禁词）。",
  },
  {
    label: "直接生成欧美风商品主图",
    type: "image" as const,
    prompt: "高腰无痕塑身衣欧美时尚棚拍主图，自然柔光，干净纯白浅灰影棚背景，突出贴合腰部防卷边面料质感，高清商业电商摄影",
  },
  {
    label: "评估广告是否需要止损",
    type: "chat" as const,
    prompt: "结合这款商品当前的 7 天 ROAS、退货率和分尺码库存，给出 Meta 与 TikTok 广告的预算调整与止损红线建议。",
  },
];

export default function ChatPage({ pendingChat, onLaunchFullPlan }: ChatPageProps) {
  const [skus, setSkus] = useState<QuickSku[]>([]);
  const [skuCode, setSkuCode] = useState("SW-SHAPE-001");
  const [messages, setMessages] = useState<MessageItem[]>([]);
  const [input, setInput] = useState("");
  const [sending, setSending] = useState(false);
  const [generatingImg, setGeneratingImg] = useState(false);
  const [error, setError] = useState("");

  const scrollRef = useRef<HTMLDivElement | null>(null);
  const textareaRef = useRef<HTMLTextAreaElement | null>(null);

  useEffect(() => {
    apiRequest<{ items: QuickSku[] }>("/api/products")
      .then((res) => {
        setSkus(res.items);
        if (res.items.length > 0 && !res.items.some((s) => s.sku_code === skuCode)) {
          setSkuCode(res.items[0].sku_code);
        }
      })
      .catch(() => {
        // Non-blocking
      });
  }, []);

  useEffect(() => {
    if (scrollRef.current) {
      scrollRef.current.scrollTop = scrollRef.current.scrollHeight;
    }
  }, [messages, sending, generatingImg]);

  const sendChatMessage = async (textOverride?: string, skuOverride?: string) => {
    const text = (textOverride ?? input).trim();
    const targetSku = skuOverride ?? skuCode;
    if (!text || sending || generatingImg) return;

    const userMsg: MessageItem = {
      id: `u-${Date.now()}`,
      role: "user",
      content: text,
    };
    const nextMessages = [...messages, userMsg];
    setMessages(nextMessages);
    setInput("");
    setError("");
    setSending(true);

    try {
      const historyPayload = nextMessages
        .filter((m) => !m.image)
        .slice(-12)
        .map((m) => ({ role: m.role, content: m.content }));

      const res = await apiRequest<ChatResponse>("/api/agent/chat", {
        method: "POST",
        body: JSON.stringify({
          sku_id: targetSku,
          messages: historyPayload,
          window_days: 30,
        }),
      });

      setMessages((prev) => [
        ...prev,
        {
          id: `a-${Date.now()}`,
          role: "assistant",
          content: res.reply,
          meta: {
            model: res.model,
            latency_ms: res.latency_ms,
            sku_code: res.sku_context.sku_code,
            sample_count: res.sku_context.sample_count,
            roas_7d: res.sku_context.roas_7d,
            warnings: res.compliance_warnings,
          },
        },
      ]);
    } catch (e) {
      setError(e instanceof Error ? e.message : "对话请求失败，请稍后重试");
    } finally {
      setSending(false);
    }
  };

  const handleGenerateImage = async (promptOverride?: string) => {
    const promptText = (promptOverride ?? input).trim();
    if (!promptText || sending || generatingImg) {
      setError("请先在下方输入框描述你想生成的商品主图画面");
      return;
    }

    const userMsg: MessageItem = {
      id: `u-img-${Date.now()}`,
      role: "user",
      content: `🎨 生成商品主图：${promptText}`,
    };
    setMessages((prev) => [...prev, userMsg]);
    if (!promptOverride) setInput("");
    setError("");
    setGeneratingImg(true);

    try {
      const res = await apiRequest<ImageResponse>("/api/creative/generate-image", {
        method: "POST",
        body: JSON.stringify({
          prompt: promptText,
          sku_code: skuCode,
        }),
      });

      setMessages((prev) => [
        ...prev,
        {
          id: `a-img-${Date.now()}`,
          role: "assistant",
          content: res.fallback_note
            ? `已为你生成商品主图（${res.fallback_note}）`
            : "已为你生成商品主图，可直接下载用于独立站或社媒素材：",
          image: res,
          meta: {
            model: res.model,
            latency_ms: res.latency_ms,
            sku_code: skuCode,
          },
        },
      ]);
    } catch (e) {
      setError(e instanceof Error ? e.message : "生图失败，请检查生图服务状态");
    } finally {
      setGeneratingImg(false);
    }
  };

  useEffect(() => {
    if (!pendingChat) return;
    setSkuCode(pendingChat.skuCode);
    if (pendingChat.autoSend && pendingChat.initialPrompt.trim()) {
      void sendChatMessage(pendingChat.initialPrompt, pendingChat.skuCode);
    } else {
      setInput(pendingChat.initialPrompt);
      setTimeout(() => textareaRef.current?.focus(), 60);
    }
  }, [pendingChat?.nonce]);

  const currentSkuObj = skus.find((s) => s.sku_code === skuCode);

  return (
    <div className="h-full max-w-5xl mx-auto flex flex-col gap-4">
      {/* Top Studio Header */}
      <div className="bg-white rounded-2xl border border-slate-200/80 px-4 py-3 flex flex-wrap items-center justify-between gap-3 shrink-0 shadow-sm">
        <div className="flex flex-wrap items-center gap-3">
          <div className="flex items-center gap-2">
            <span className="w-8 h-8 rounded-xl bg-violet-100 text-violet-700 flex items-center justify-center">
              <Sparkles className="w-4 h-4" />
            </span>
            <div>
              <div className="font-bold text-sm text-slate-900">AI 运营对话 & 主图创作台</div>
              <div className="text-[11px] text-slate-500 flex items-center gap-1">
                <Database className="w-3 h-3 text-emerald-600" />
                实时接入当前商品数据库 · 切换商品即刻得出不同结论
              </div>
            </div>
          </div>

          <select
            value={skuCode}
            onChange={(e) => setSkuCode(e.target.value)}
            className="text-xs font-medium bg-slate-50 border border-slate-200 rounded-xl px-3 py-1.5 text-slate-800 focus:outline-none focus:border-violet-400"
          >
            {skus.length === 0 ? (
              <option value="SW-SHAPE-001">SW-SHAPE-001 · 高腰无痕塑身衣</option>
            ) : (
              skus.map((s) => (
                <option key={s.sku_code} value={s.sku_code}>
                  {s.sku_code} · {s.title.slice(0, 26)}
                  {(s.metrics_7d.bad_review_rate_7d_pct ?? 0) >= 35 ? " [差评预警]" : ""}
                </option>
              ))
            )}
          </select>

          {currentSkuObj && (
            <div className="hidden md:flex items-center gap-2 text-[11px] text-slate-500">
              <span>库存 {currentSkuObj.stock_qty}</span>
              <span>·</span>
              <span>
                7天差评率{" "}
                <strong className="text-slate-700">
                  {currentSkuObj.metrics_7d.bad_review_rate_7d_pct ?? "—"}%
                </strong>
              </span>
              <span>·</span>
              <span>
                ROAS{" "}
                <strong className="text-slate-700">
                  {currentSkuObj.metrics_7d.roas_7d ?? "—"}
                </strong>
              </span>
            </div>
          )}
        </div>

        <div className="flex items-center gap-2">
          <button
            onClick={() =>
              onLaunchFullPlan({
                skuCode,
                mode: "new_launch",
                goalText:
                  input.trim() ||
                  messages.filter((m) => m.role === "user").slice(-1)[0]?.content ||
                  `全面优化 ${skuCode} 的英文商品页、TikTok 脚本与广告投放方案`,
              })
            }
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl bg-violet-50 text-violet-700 hover:bg-violet-100 text-xs font-semibold transition"
          >
            <Wand2 className="w-3.5 h-3.5" />
            生成全链路审批方案
          </button>
          {messages.length > 0 && (
            <button
              onClick={() => setMessages([])}
              className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-xl text-xs text-slate-500 hover:bg-slate-100"
              title="清空当前对话"
            >
              <Trash2 className="w-3.5 h-3.5" />
              清空
            </button>
          )}
        </div>
      </div>

      {error && (
        <div className="px-4 py-2.5 rounded-xl bg-rose-50 border border-rose-200 text-rose-700 text-xs shrink-0">
          {error}
        </div>
      )}

      {/* Scrollable Conversation Stream */}
      <div
        ref={scrollRef}
        className="flex-1 overflow-y-auto bg-white rounded-2xl border border-slate-200/80 p-5 space-y-5 shadow-sm"
      >
        {messages.length === 0 ? (
          <div className="h-full flex flex-col items-center justify-center text-center max-w-2xl mx-auto space-y-6 py-8">
            <div className="w-12 h-12 rounded-2xl bg-gradient-to-br from-violet-600 to-fuchsia-600 text-white flex items-center justify-center shadow-md shadow-violet-200">
              <Sparkles className="w-6 h-6" />
            </div>
            <div className="space-y-1.5">
              <h2 className="text-lg font-bold text-slate-900">
                开始与 AI 运营专家自由对话，或直接生成商品主图
              </h2>
              <p className="text-xs text-slate-500 leading-relaxed">
                你可以在下方宽敞输入框中自由编辑长提示词模板，连续追问修改英文 Listing、短视频口播、广告止损策略，
                或点击「直接生图」实时生成高质感商品图片。
              </p>
            </div>
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 w-full">
              {STARTERS.map((s) => (
                <button
                  key={s.label}
                  onClick={() =>
                    s.type === "image"
                      ? void handleGenerateImage(s.prompt)
                      : void sendChatMessage(s.prompt)
                  }
                  className="text-left p-3.5 rounded-xl border border-slate-200 hover:border-violet-300 hover:bg-violet-50/40 transition space-y-1"
                >
                  <div className="text-xs font-semibold text-slate-900 flex items-center gap-1.5">
                    {s.type === "image" ? (
                      <ImageIcon className="w-3.5 h-3.5 text-fuchsia-600" />
                    ) : (
                      <Sparkles className="w-3.5 h-3.5 text-violet-600" />
                    )}
                    {s.label}
                  </div>
                  <div className="text-[11px] text-slate-500 line-clamp-2">{s.prompt}</div>
                </button>
              ))}
            </div>
          </div>
        ) : (
          messages.map((m) => (
            <div
              key={m.id}
              className={`flex ${m.role === "user" ? "justify-end" : "justify-start"}`}
            >
              <div
                className={`max-w-[85%] rounded-2xl px-4 py-3 text-sm leading-relaxed space-y-3 ${
                  m.role === "user"
                    ? "bg-gradient-to-r from-violet-600 to-fuchsia-600 text-white shadow-sm"
                    : "bg-slate-50 border border-slate-200/80 text-slate-800"
                }`}
              >
                <div className="whitespace-pre-wrap break-words">{m.content}</div>

                {m.image && (
                  <div className="space-y-2.5 pt-1">
                    <div className="rounded-xl overflow-hidden border border-slate-200 bg-white max-w-md shadow-sm">
                      <img
                        src={m.image.image_data_url}
                        alt={m.image.prompt_used}
                        className="w-full h-auto block"
                      />
                    </div>
                    <div className="flex flex-wrap items-center justify-between gap-2 text-[11px] text-slate-500">
                      <span>
                        引擎：
                        {m.image.provider === "modelscope"
                          ? "魔搭云端高清商拍"
                          : m.image.provider === "gemini"
                            ? "Google Gemini"
                            : "本机 RTX 4070"}{" "}
                        · {m.image.model} · {(m.image.latency_ms / 1000).toFixed(1)}s
                      </span>
                      <a
                        href={m.image.image_data_url}
                        download={m.image.file_name}
                        className="inline-flex items-center gap-1 px-3 py-1 rounded-lg bg-violet-600 text-white font-medium hover:bg-violet-700"
                      >
                        <Download className="w-3.5 h-3.5" />
                        下载原图
                      </a>
                    </div>
                    <div className="text-[11px] text-slate-400">
                      实际生图提示词：{m.image.prompt_used}
                    </div>
                  </div>
                )}

                {m.meta?.warnings && m.meta.warnings.length > 0 && (
                  <div className="p-2.5 rounded-xl bg-amber-50 border border-amber-200 text-amber-800 text-xs flex items-start gap-1.5">
                    <AlertTriangle className="w-3.5 h-3.5 shrink-0 mt-0.5" />
                    <div>
                      合规提示：检测到 {m.meta.warnings.length} 处需注意用词（
                      {m.meta.warnings.map((w) => w.description).join("；")}）
                    </div>
                  </div>
                )}

                {m.role === "assistant" && m.meta && !m.image && (
                  <div className="pt-2 border-t border-slate-200/70 flex flex-wrap items-center gap-2 text-[11px] text-slate-400">
                    <span>
                      数据源：{m.meta.sku_code} 实时库（有效评论 {m.meta.sample_count ?? 0} 条 ·
                      ROAS {m.meta.roas_7d ?? "—"}）
                    </span>
                    <span>·</span>
                    <span>
                      {m.meta.model} · {(m.meta.latency_ms / 1000).toFixed(1)}s
                    </span>
                  </div>
                )}
              </div>
            </div>
          ))
        )}

        {(sending || generatingImg) && (
          <div className="flex justify-start">
            <div className="rounded-2xl px-4 py-3 bg-violet-50 border border-violet-100 text-violet-700 text-xs font-medium flex items-center gap-2">
              <Loader2 className="w-4 h-4 animate-spin" />
              {generatingImg
                ? "正在调用 AI 生图引擎渲染商品主图，请稍候..."
                : `正在查询 ${skuCode} 实时经营数据并生成回答...`}
            </div>
          </div>
        )}
      </div>

      {/* Spacious Resizable Composer */}
      <div className="bg-white rounded-2xl border border-slate-200 shadow-md shadow-violet-100/40 p-3.5 space-y-2.5 shrink-0 focus-within:border-violet-400 focus-within:ring-4 focus-within:ring-violet-100 transition">
        <textarea
          ref={textareaRef}
          value={input}
          onChange={(e) => setInput(e.target.value)}
          onKeyDown={(e) => {
            if ((e.ctrlKey || e.metaKey) && e.key === "Enter") {
              e.preventDefault();
              void sendChatMessage();
            }
          }}
          rows={5}
          placeholder="在这里自由输入或修改模板内容（支持上下拖拽右下角调大编辑区，Ctrl + Enter 发送）..."
          className="w-full min-h-[120px] max-h-[300px] resize-y border-0 focus:ring-0 focus:outline-none text-sm text-slate-800 placeholder:text-slate-400 leading-relaxed"
        />
        <div className="flex flex-wrap items-center justify-between gap-2 pt-2 border-t border-slate-100">
          <div className="text-[11px] text-slate-400">
            提示：可直接修改套用模板里的【商品/卖点】占位符；想出图时点击「直接生图」
          </div>
          <div className="flex items-center gap-2">
            <button
              type="button"
              disabled={sending || generatingImg}
              onClick={() => void handleGenerateImage()}
              className="inline-flex items-center gap-1.5 px-4 py-2 rounded-xl bg-fuchsia-50 border border-fuchsia-200 text-fuchsia-700 text-xs font-semibold hover:bg-fuchsia-100 disabled:opacity-50 transition"
            >
              <ImageIcon className="w-4 h-4" />
              直接生图
            </button>
            <button
              type="button"
              disabled={sending || generatingImg || !input.trim()}
              onClick={() => void sendChatMessage()}
              className="inline-flex items-center gap-1.5 px-5 py-2 rounded-xl bg-gradient-to-r from-violet-600 to-fuchsia-600 text-white text-xs font-semibold hover:opacity-95 shadow-sm disabled:opacity-50 transition"
            >
              <Send className="w-3.5 h-3.5" />
              发送对话
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}
