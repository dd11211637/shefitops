import { useEffect, useState } from "react";
import { BookOpen, Plus, RefreshCw, ShieldCheck, Sliders } from "lucide-react";
import { apiRequest, AuthUser } from "../api/client";

interface KbDoc {
  id: number;
  doc_key: string;
  title: string;
  doc_type: string;
  category: string;
  content_md: string;
  version: number;
}

interface SkillRow {
  skill_key: string;
  name: string;
  version: string;
  is_enabled: boolean;
}

interface RuleRow {
  id: number;
  rule_code: string;
  name: string;
  pattern: string;
  severity: string;
  category: string;
  suggestion: string;
}

const DOC_TYPE_ZH: Record<string, string> = {
  brand: "品牌规范",
  product: "面料与工艺",
  size_chart: "尺码换算",
  compliance: "平台合规",
  experience: "运营经验",
};

export default function HarnessPage({ user }: { user: AuthUser }) {
  const isAdmin = user.role === "admin";
  const [subTab, setSubTab] = useState<"rules" | "kb" | "skills">("rules");
  const [docs, setDocs] = useState<KbDoc[]>([]);
  const [skills, setSkills] = useState<SkillRow[]>([]);
  const [rules, setRules] = useState<RuleRow[]>([]);
  const [activeRuleVer, setActiveRuleVer] = useState(1);
  const [msg, setMsg] = useState("");
  const [error, setError] = useState("");

  const [newRuleName, setNewRuleName] = useState("");
  const [newRulePattern, setNewRulePattern] = useState("");
  const [newRuleSug, setNewRuleSug] = useState("改为温和的外观修饰与舒适度描述");

  const loadAll = async () => {
    try {
      setError("");
      const [kbRes, skillRes, ruleRes] = await Promise.all([
        apiRequest<{ items: KbDoc[] }>("/api/kb/documents"),
        apiRequest<{ items: SkillRow[] }>("/api/skills"),
        apiRequest<{ active_rule_version: number; items: RuleRow[] }>("/api/compliance-rules"),
      ]);
      setDocs(kbRes.items);
      setSkills(skillRes.items);
      setRules(ruleRes.items);
      setActiveRuleVer(ruleRes.active_rule_version);
    } catch (e) {
      setError(e instanceof Error ? e.message : "加载知识与合规库失败");
    }
  };

  useEffect(() => {
    void loadAll();
  }, []);

  const handleReindex = async () => {
    try {
      setMsg("正在更新知识库检索索引...");
      const res = await apiRequest<{ documents_indexed: number; chunks_created: number }>(
        "/api/kb/reindex",
        { method: "POST" }
      );
      setMsg(`知识库已同步更新：共 ${res.documents_indexed} 篇指南已生效。`);
    } catch (e) {
      setError(e instanceof Error ? e.message : "更新索引失败");
      setMsg("");
    }
  };

  const addRule = async () => {
    if (!newRuleName.trim() || !newRulePattern.trim()) return;
    try {
      setError("");
      const code = `COMP-CUSTOM-${Date.now().toString().slice(-4)}`;
      await apiRequest("/api/compliance-rules", {
        method: "POST",
        body: JSON.stringify({
          rule_code: code,
          name: newRuleName.trim(),
          pattern: newRulePattern.trim(),
          match_type: "keyword",
          severity: "BLOCK",
          category: "all",
          platform: "all",
          suggestion: newRuleSug.trim() || "请替换为合规外观修饰词",
        }),
      });
      setNewRuleName("");
      setNewRulePattern("");
      setMsg("已新增禁用词规则，新生成的文案将立即受此规则拦截保护。");
      await loadAll();
    } catch (e) {
      setError(e instanceof Error ? e.message : "新增规则失败");
    }
  };

  const toggleSkill = async (skillKey: string, enabled: boolean) => {
    try {
      await apiRequest(`/api/skills/${skillKey}`, {
        method: "PATCH",
        body: JSON.stringify({ is_enabled: !enabled }),
      });
      await loadAll();
    } catch (e) {
      setError(e instanceof Error ? e.message : "切换状态失败");
    }
  };

  return (
    <div className="max-w-6xl mx-auto space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold text-slate-900">品牌合规与知识库</h1>
          <p className="text-sm text-slate-500">
            管理 TikTok / Meta 广告违禁词、女装尺码换算表与品牌话术规范，让 AI 越用越懂你的店
          </p>
        </div>
        <div className="inline-flex rounded-xl bg-white border border-slate-200 p-1 text-xs font-medium">
          <button
            onClick={() => setSubTab("rules")}
            className={`px-3.5 py-1.5 rounded-lg ${
              subTab === "rules" ? "bg-violet-600 text-white" : "text-slate-600"
            }`}
          >
            违禁词库 ({rules.length})
          </button>
          <button
            onClick={() => setSubTab("kb")}
            className={`px-3.5 py-1.5 rounded-lg ${
              subTab === "kb" ? "bg-violet-600 text-white" : "text-slate-600"
            }`}
          >
            品牌与尺码知识 ({docs.length})
          </button>
          <button
            onClick={() => setSubTab("skills")}
            className={`px-3.5 py-1.5 rounded-lg ${
              subTab === "skills" ? "bg-violet-600 text-white" : "text-slate-600"
            }`}
          >
            AI 技能开关 ({skills.length})
          </button>
        </div>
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

      {subTab === "rules" && (
        <div className="bg-white rounded-2xl border border-slate-200/80 shadow-sm p-5 space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2 font-bold text-sm text-slate-900">
              <ShieldCheck className="w-4 h-4 text-rose-500" />
              平台违禁词自动拦截表（当前规则版本 v{activeRuleVer}）
            </div>
            <span className="text-xs text-slate-400">
              红色为硬拦截（自动触发 AI 重写），黄色为风险提醒
            </span>
          </div>

          {isAdmin && (
            <div className="grid grid-cols-1 md:grid-cols-4 gap-2.5 p-3.5 rounded-xl bg-slate-50 border border-slate-100">
              <input
                value={newRuleName}
                onChange={(e) => setNewRuleName(e.target.value)}
                placeholder="规则名称，如：夸大瘦腿宣称"
                className="border border-slate-200 rounded-lg px-3 py-1.5 text-xs bg-white"
              />
              <input
                value={newRulePattern}
                onChange={(e) => setNewRulePattern(e.target.value)}
                placeholder="需拦截的英文词，如 instant slim"
                className="border border-slate-200 rounded-lg px-3 py-1.5 text-xs bg-white"
              />
              <input
                value={newRuleSug}
                onChange={(e) => setNewRuleSug(e.target.value)}
                placeholder="推荐替换表达"
                className="border border-slate-200 rounded-lg px-3 py-1.5 text-xs bg-white"
              />
              <button
                onClick={addRule}
                className="inline-flex items-center justify-center gap-1 px-3 py-1.5 rounded-lg bg-violet-600 text-white text-xs font-semibold hover:bg-violet-700"
              >
                <Plus className="w-3.5 h-3.5" />
                新增拦截词
              </button>
            </div>
          )}

          <div className="max-h-[460px] overflow-y-auto">
            <table className="w-full text-xs text-left">
              <thead className="bg-slate-50 text-slate-500 sticky top-0">
                <tr>
                  <th className="px-4 py-2.5 font-medium">风险项</th>
                  <th className="px-4 py-2.5 font-medium">级别</th>
                  <th className="px-4 py-2.5 font-medium">推荐合规替换写法</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {rules.map((r) => (
                  <tr key={r.id}>
                    <td className="px-4 py-3 font-medium text-slate-800">{r.name}</td>
                    <td className="px-4 py-3">
                      <span
                        className={`px-2 py-0.5 rounded-full font-semibold ${
                          r.severity === "BLOCK"
                            ? "bg-rose-100 text-rose-700"
                            : "bg-amber-100 text-amber-700"
                        }`}
                      >
                        {r.severity === "BLOCK" ? "硬拦截" : "风险提示"}
                      </span>
                    </td>
                    <td className="px-4 py-3 text-slate-600">{r.suggestion}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {subTab === "kb" && (
        <div className="space-y-4">
          {isAdmin && (
            <div className="flex justify-end">
              <button
                onClick={handleReindex}
                className="inline-flex items-center gap-1.5 px-4 py-2 rounded-xl bg-violet-600 text-white text-xs font-semibold hover:bg-violet-700"
              >
                <RefreshCw className="w-3.5 h-3.5" />
                同步刷新知识库索引
              </button>
            </div>
          )}
          <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
            {docs.map((d) => (
              <div
                key={d.id}
                className="bg-white rounded-2xl border border-slate-200/80 p-4 space-y-2 shadow-sm"
              >
                <div className="flex items-center justify-between gap-2">
                  <span className="font-bold text-sm text-slate-900 flex items-center gap-1.5">
                    <BookOpen className="w-4 h-4 text-violet-600 shrink-0" />
                    {d.title}
                  </span>
                  <span className="px-2 py-0.5 rounded-full bg-violet-50 text-violet-700 text-[11px] shrink-0">
                    {DOC_TYPE_ZH[d.doc_type] || d.doc_type}
                  </span>
                </div>
                <p className="text-xs text-slate-600 line-clamp-3 leading-relaxed">
                  {d.content_md}
                </p>
              </div>
            ))}
          </div>
        </div>
      )}

      {subTab === "skills" && (
        <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
          {skills.map((s) => (
            <div
              key={s.skill_key}
              className="bg-white rounded-2xl border border-slate-200/80 p-4 shadow-sm flex items-center justify-between gap-3"
            >
              <div>
                <div className="font-bold text-sm text-slate-900 flex items-center gap-1.5">
                  <Sliders className="w-4 h-4 text-violet-600" />
                  {s.name}
                </div>
                <div className="text-xs text-slate-400 mt-0.5">标准运营规范 v{s.version}</div>
              </div>
              {isAdmin ? (
                <button
                  onClick={() => toggleSkill(s.skill_key, s.is_enabled)}
                  className={`px-3 py-1.5 rounded-full text-xs font-semibold transition ${
                    s.is_enabled
                      ? "bg-emerald-100 text-emerald-800 hover:bg-emerald-200"
                      : "bg-slate-100 text-slate-500 hover:bg-slate-200"
                  }`}
                >
                  {s.is_enabled ? "已开启" : "已关闭"}
                </button>
              ) : (
                <span className="text-xs text-slate-500">{s.is_enabled ? "已开启" : "已关闭"}</span>
              )}
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
