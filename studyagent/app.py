"""Flask Web UI：把 Agent 包装成可直接使用的产品。

用法：
    python app.py            # 默认 http://127.0.0.1:5000
"""
from __future__ import annotations

from flask import Flask, jsonify, request, Response

from agent import Agent
from cli import make_agent
from config import USE_MOCK_LLM

app = Flask(__name__)
agent = make_agent()


@app.route("/")
def index():
    return Response(INDEX_HTML, mimetype="text/html; charset=utf-8")


@app.route("/api/chat", methods=["POST"])
def chat():
    data = request.get_json(silent=True) or {}
    question = (data.get("question") or "").strip()
    if not question:
        return jsonify({"error": "question 不能为空"}), 400
    result = agent.run(question)
    return jsonify(result.to_dict())


@app.route("/api/tools")
def tools():
    return jsonify({"tools": agent.registry.names(),
                    "llm": "mock" if USE_MOCK_LLM else "openai-compatible"})


INDEX_HTML = """<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>StudyAgent · 带工具调用的学习助手</title>
<style>
  :root{--ink:#1c1917;--mut:#78716c;--line:#e7e2da;--acc:#9a3b1f;--bg:#faf8f4;--card:#fff}
  *{box-sizing:border-box}
  body{margin:0;font-family:-apple-system,"Microsoft YaHei",sans-serif;background:var(--bg);color:var(--ink);line-height:1.6}
  .wrap{max-width:760px;margin:32px auto;padding:0 18px}
  h1{font-size:24px;margin:0 0 4px}
  .sub{color:var(--mut);font-size:13px;margin-bottom:20px}
  .card{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:18px;box-shadow:0 6px 20px -12px rgba(0,0,0,.2)}
  textarea{width:100%;min-height:76px;border:1px solid var(--line);border-radius:8px;padding:10px;font:inherit;resize:vertical}
  button{margin-top:10px;background:var(--acc);color:#fff;border:0;border-radius:8px;padding:9px 20px;font-size:14px;cursor:pointer}
  button:disabled{opacity:.5;cursor:wait}
  .msg{margin-top:16px;padding:12px 14px;border-radius:8px;background:#f3eee6;white-space:pre-wrap;font-size:14px}
  .trace{margin-top:10px;font-size:12px;color:var(--mut);border-top:1px dashed var(--line);padding-top:8px}
  .trace div{padding:3px 0}
  .tag{display:inline-block;background:var(--acc);color:#fff;border-radius:4px;padding:0 6px;font-size:11px;margin-right:6px}
  .hint{font-size:12px;color:var(--mut);margin-top:14px}
</style>
</head>
<body>
<div class="wrap">
  <h1>StudyAgent</h1>
  <div class="sub">带工具调用的学习助手 · 检索文档 / 记忆 / 计算</div>
  <div class="card">
    <textarea id="q" placeholder="试试：RAG 是什么？  或者：记住 我的名字是小明  或者：计算 12*(3+4)"></textarea><br>
    <button id="send">发送</button>
    <label style="margin-left:12px;font-size:13px;color:var(--mut)">
      <input type="checkbox" id="showtrace" checked> 显示工具调用轨迹
    </label>
    <div id="out"></div>
    <div class="hint">先运行 <code>python ingest.py</code> 导入文档，才能检索知识库。</div>
  </div>
</div>
<script>
const $ = s => document.querySelector(s);
$('#send').onclick = async () => {
  const q = $('#q').value.trim();
  if (!q) return;
  const btn = $('#send'); btn.disabled = true; btn.textContent = '思考中…';
  $('#out').innerHTML = '';
  try {
    const r = await fetch('/api/chat', {method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({question:q})});
    const d = await r.json();
    let html = '<div class="msg">' + esc(d.answer || d.error || '') + '</div>';
    if ($('#showtrace').checked && d.trace) {
      html += '<div class="trace"><b>工具调用轨迹</b>';
      d.trace.forEach(s => {
        html += '<div><span class="tag">' + s.step + '</span>' + esc(s.action) +
          (s.tool ? ' → ' + esc(s.tool) + ' ' + esc(JSON.stringify(s.arguments)) : '') + '</div>';
      });
      html += '</div>';
    }
    $('#out').innerHTML = html;
  } catch(e) { $('#out').innerHTML = '<div class="msg">请求失败：' + esc(String(e)) + '</div>'; }
  finally { btn.disabled = false; btn.textContent = '发送'; }
};
function esc(s){return String(s).replace(/[&<>]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;'}[c]));}
</script>
</body>
</html>
"""

if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5000, debug=False)
