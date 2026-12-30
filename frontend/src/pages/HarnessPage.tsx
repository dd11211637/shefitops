import { useEffect, useState } from "react";
import { BookOpen, Cpu, Plus, RefreshCw, ShieldCheck, Terminal } from "lucide-react";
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
  owner_agent: string;
  file_path: string;
  content_sha256: string;
  is_enabled: boolean;
}

interface RuleRow {
  id: number;
  rule_code: string;
  name: string;
  pattern: string;
  match_type: string;
  severity: string;
  category: string;
  platform: string;
  suggestion: string;
}

export default function HarnessPage({ user }: { user: AuthUser }) {
  const isAdmin = user.role === "admin";
  const [docs, setDocs] = useState<KbDoc[]>([]);
  const [skills, setSkills] = useState<SkillRow[]>([]);
  const [rules, setRules] = useState<RuleRow[]>([]);
  const [activeRuleVer, setActiveRuleVer] = useState<number>(1);
  const [reindexMsg, setReindexMsg] = useState<string>("");
  const [error, setError] = useState<string>("");

  // New rule quick form
  const [newRuleCode, setNewRuleCode] = useState("");
  const [newRuleName, setNewRuleName] = useState("");
  const [newRulePattern, setNewRulePattern] = useState("");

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
      setError(e instanceof Error ? e.message : "加载 Harness 数据失败");
    }
  };

  useEffect(() => {
    void loadAll();
  }, []);

  const handleReindex = async () => {
    try {
      setReindexMsg("正在重建向量索引...");
      const res = await apiRequest<{
        documents_indexed: number;
        chunks_created: number;
        rag_fallback: string | null;
      }>("/api/kb/reindex", { method: "POST" });
      setReindexMsg(
        `已完成：${res.documents_indexed} 篇文档 / ${res.chunks_created} chunks` +
          (res.rag_fallback ? `（当前降级模式：${res.rag_fallback}）` : "（1024 维 pgvector + BM25 混合检索已就绪）")
      );
    } catch (e) {
      setError(e instanceof Error ? e.message : "重建索引失败");
      setReindexMsg("");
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
      setError(e instanceof Error ? e.message : "切换 Skill 状态失败");
    }
  };

  const addRule = async () => {
    if (!newRuleCode || !newRuleName || !newRulePattern) return;
    try {
      setError("");
      await apiRequest("/api/compliance-rules", {
        method: "POST",
        body: JSON.stringify({
          rule_code: newRuleCode,
          name: newRuleName,
          pattern: newRulePattern,
          match_type: "keyword",
          severity: "BLOCK",
          category: "all",
          platform: "all",
          suggestion: "请替换为合规外观修饰词",
        }),
      });
      setNewRuleCode("");
      setNewRuleName("");
      setNewRulePattern("");
      await loadAll();
    } catch (e) {
      setError(e instanceof Error ? e.message : "新增规则失败");
    }
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-xl font-bold text-slate-900">02 Harness 层 · 知识库 / Skill 库 / 合规规则</h2>
          <p className="text-sm text-slate-500">
            混合 RAG（pgvector + BM25 + RRF K=30）、版本化 SKILL.md 与防漂移合规红线
          </p>
        </div>
        <div className="flex items-center gap-3">
          <span className="px-3 py-1.5 rounded-lg bg-slate-900 text-white text-xs font-mono">
            active_rule_version: v{activeRuleVer}
          </span>
          {isAdmin && (
            <button
              onClick={handleReindex}
              className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-brand-600 text-white text-sm font-medium hover:bg-brand-700"
            >
              <RefreshCw className="w-4 h-4" />
              重建向量索引
            </button>
          )}
        </div>
      </div>

      {error && (
        <div className="p-3 rounded-lg bg-red-50 border border-red-200 text-red-700 text-sm">
          {error}
        </div>
      )}
      {reindexMsg && (
        <div className="p-3 rounded-lg bg-emerald-50 border border-emerald-200 text-emerald-800 text-sm">
          {reindexMsg}
        </div>
      )}

      {/* Skills Registry */}
      <div className="bg-white rounded-xl border border-slate-200 shadow-sm p-4">
        <h3 className="font-semibold text-slate-800 mb-3 flex items-center gap-2">
          <Cpu className="w-4 h-4 text-brand-600" />
          Skill 库（skills/*/SKILL.md）
        </h3>
        <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-3">
          {skills.map((s) => (
            <div key={s.skill_key} className="p-3 rounded-lg border border-slate-200 bg-slate-50">
              <div className="flex items-center justify-between mb-1">
                <span className="font-mono text-sm font-semibold text-slate-900">{s.skill_key}</span>
                <span className="text-xs px-2 py-0.5 rounded bg-slate-200 text-slate-700">
                  v{s.version}
                </span>
              </div>
              <div className="text-xs text-slate-600 mb-2">{s.name}</div>
              <div className="flex items-center justify-between text-xs">
                <span className="font-mono text-slate-400">sha256:{s.content_sha256.slice(0, 10)}</span>
                {isAdmin ? (
                  <button
                    onClick={() => toggleSkill(s.skill_key, s.is_enabled)}
                    className={`px-2 py-0.5 rounded font-medium ${
                      s.is_enabled
                        ? "bg-emerald-100 text-emerald-800"
                        : "bg-slate-200 text-slate-600"
                    }`}
                  >
                    {s.is_enabled ? "已启用" : "已停用"}
                  </button>
                ) : (
                  <span className="text-slate-500">{s.is_enabled ? "已启用" : "已停用"}</span>
                )}
              </div>
            </div>
          ))}
        </div>
      </div>

      {/* Compliance Rules */}
      <div className="bg-white rounded-xl border border-slate-200 shadow-sm p-4 space-y-4">
        <div className="flex items-center justify-between">
          <h3 className="font-semibold text-slate-800 flex items-center gap-2">
            <ShieldCheck className="w-4 h-4 text-rose-600" />
            合规规则库（共 {rules.length} 条；任何写操作原子递增 active_rule_version）
          </h3>
        </div>

        {isAdmin && (
          <div className="grid grid-cols-1 md:grid-cols-4 gap-2 p-3 rounded-lg bg-slate-50 border">
            <input
              value={newRuleCode}
              onChange={(e) => setNewRuleCode(e.target.value)}
              placeholder="规则码如 COMP-BLOCK-099"
              className="border rounded px-2.5 py-1.5 text-xs"
            />
            <input
              value={newRuleName}
              onChange={(e) => setNewRuleName(e.target.value)}
              placeholder="规则名称"
              className="border rounded px-2.5 py-1.5 text-xs"
            />
            <input
              value={newRulePattern}
              onChange={(e) => setNewRulePattern(e.target.value)}
              placeholder="禁用词 / 正则"
              className="border rounded px-2.5 py-1.5 text-xs"
            />
            <button
              onClick={addRule}
              className="inline-flex items-center justify-center gap-1 px-3 py-1.5 rounded bg-slate-900 text-white text-xs font-medium hover:bg-slate-800"
            >
              <Plus className="w-3.5 h-3.5" />
              新增 BLOCK 规则
            </button>
          </div>
        )}

        <div className="max-h-64 overflow-y-auto">
          <table className="w-full text-xs text-left">
            <thead className="bg-slate-50 text-slate-600 sticky top-0">
              <tr>
                <th className="px-3 py-2">规则码</th>
                <th className="px-3 py-2">名称</th>
                <th className="px-3 py-2">级别 / 品类</th>
                <th className="px-3 py-2">替代建议</th>
              </tr>
            </thead>
            <tbody className="divide-y">
              {rules.map((r) => (
                <tr key={r.id}>
                  <td className="px-3 py-2 font-mono">{r.rule_code}</td>
                  <td className="px-3 py-2 font-medium">{r.name}</td>
                  <td className="px-3 py-2">
                    <span
                      className={`px-1.5 py-0.5 rounded font-semibold ${
                        r.severity === "BLOCK"
                          ? "bg-rose-100 text-rose-700"
                          : "bg-amber-100 text-amber-700"
                      }`}
                    >
                      {r.severity}
                    </span>{" "}
                    <span className="text-slate-500">{r.category}</span>
                  </td>
                  <td className="px-3 py-2 text-slate-600">{r.suggestion}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>

      {/* KB Documents & CLI Tools */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
        <div className="bg-white rounded-xl border border-slate-200 shadow-sm p-4">
          <h3 className="font-semibold text-slate-800 mb-3 flex items-center gap-2">
            <BookOpen className="w-4 h-4 text-emerald-600" />
            知识库文档（共 {docs.length} 篇）
          </h3>
          <div className="max-h-60 overflow-y-auto space-y-2">
            {docs.map((d) => (
              <div key={d.id} className="p-2.5 rounded-lg border border-slate-100 bg-slate-50">
                <div className="flex items-center justify-between text-xs">
                  <span className="font-semibold text-slate-800">{d.title}</span>
                  <span className="font-mono text-slate-500">
                    {d.doc_type} · {d.category} · v{d.version}
                  </span>
                </div>
                <p className="text-xs text-slate-500 mt-1 line-clamp-2">{d.content_md}</p>
              </div>
            ))}
          </div>
        </div>

        <div className="bg-white rounded-xl border border-slate-200 shadow-sm p-4">
          <h3 className="font-semibold text-slate-800 mb-3 flex items-center gap-2">
            <Terminal className="w-4 h-4 text-slate-700" />
            统一只读工具 & CLI 入口
          </h3>
          <div className="space-y-2 text-xs font-mono bg-slate-900 text-slate-100 p-3 rounded-lg">
            <div>python -m app.cli seed-harness</div>
            <div>python -m app.cli list-skills</div>
            <div>python -m app.cli search-kb --query "shapewear roll down"</div>
            <div>python -m app.cli pain-points --sku SW-SHAPE-001 --window-days 7</div>
            <div>python -m app.cli scan-compliance --text "b.u.r.n f.a.t"</div>
            <div>python -m app.cli run-subagent --agent product_research --sku SW-SHAPE-001</div>
          </div>
        </div>
      </div>
    </div>
  );
}
