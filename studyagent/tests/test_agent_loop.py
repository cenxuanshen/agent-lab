"""StudyAgent 冒烟测试：不联网、不需要 API Key，验证引擎核心链路。

运行：
    cd studyagent
    python -m unittest discover -s tests -v
"""
import sys
import tempfile
import unittest
from pathlib import Path

# 让测试能直接 import 到 studyagent 下的模块（agent / llm / tools / config）
ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from agent import Agent, AgentResult          # noqa: E402
from llm import MockLLM                        # noqa: E402
from tools import BM25Index, MemoryStore, Tool, ToolRegistry, chunk_text  # noqa: E402


class RegistryTest(unittest.TestCase):
    def test_openai_schema_shape(self):
        reg = ToolRegistry()
        reg.register(Tool(
            name="echo",
            description="原样返回文本",
            parameters={"type": "object",
                        "properties": {"text": {"type": "string"}},
                        "required": ["text"]},
            func=lambda text: text,
        ))
        tools = reg.openai_tools()
        self.assertEqual(len(tools), 1)
        self.assertEqual(tools[0]["type"], "function")
        self.assertEqual(tools[0]["function"]["name"], "echo")
        self.assertIn("parameters", tools[0]["function"])

    def test_unknown_tool_does_not_raise(self):
        reg = ToolRegistry()
        result = reg.call("not_exist", {})
        self.assertIsInstance(result, str)
        self.assertIn("not_exist", result)

    def test_bad_arguments_does_not_raise(self):
        reg = ToolRegistry()
        reg.register(Tool(name="add", description="加", parameters={"type": "object"},
                          func=lambda a, b: str(a + b)))
        result = reg.call("add", '{"a": 1}')  # 缺参数，应返回错误字符串而不是抛异常
        self.assertIsInstance(result, str)


class AgentLoopTest(unittest.TestCase):
    def _agent(self, **kwargs):
        reg = ToolRegistry()
        reg.register(Tool(
            name="calculate",
            description="计算数学表达式",
            parameters={"type": "object",
                        "properties": {"expression": {"type": "string"}},
                        "required": ["expression"]},
            func=lambda expression: str(eval(expression, {"__builtins__": {}})),
        ))
        return Agent(llm=MockLLM(), registry=reg, **kwargs)

    def test_tool_is_called_and_trace_recorded(self):
        result = self._agent().run("计算 12*3 等于多少")
        self.assertIsInstance(result, AgentResult)
        self.assertTrue(result.answer)
        self.assertGreaterEqual(result.tool_calls, 1)
        tools_used = [t.get("tool") for t in result.trace if t.get("action") == "tool_call"]
        self.assertIn("calculate", tools_used)
        self.assertEqual(result.trace[-1]["action"], "final_answer")
        self.assertIn("36", "".join(t.get("result_preview", "") for t in result.trace))

    def test_max_steps_guard(self):
        class LoopLLM:
            """永远要求调用工具，用来验证步数上限保护。"""
            def chat(self, messages, tools=None):
                return {"content": "", "tool_calls": [
                    {"id": "c1", "function": {"name": "calculate",
                                              "arguments": '{"expression": "1+1"}'}}]}

        agent = Agent(llm=LoopLLM(), registry=self._agent().registry, max_steps=3)
        result = agent.run("无限循环测试")
        self.assertEqual(result.trace[-1]["action"], "max_steps_reached")
        self.assertIn("最大推理步数", result.answer)

    def test_short_memory_accumulates(self):
        agent = self._agent()
        agent.run("计算 1+1 等于多少")
        agent.run("计算 2+2 等于多少")
        self.assertEqual(len(agent.history), 4)  # 两轮 = 2 条 user + 2 条 assistant

    def test_build_tools_registers_core_set(self):
        reg = Agent.build_tools(ToolRegistry())
        names = set(reg.names())
        for expected in ("search_docs", "remember", "recall", "calculate", "now"):
            self.assertIn(expected, names)


class RagAndMemoryTest(unittest.TestCase):
    def test_bm25_prefers_relevant_chunk(self):
        index = BM25Index()
        index.build([
            {"text": "Agent 通过 ReAct 循环调用工具，观察结果后再决策。", "source": "a.md"},
            {"text": "红烧肉的做法需要冰糖、生抽与八角。", "source": "b.md"},
        ])
        hits = index.search("ReAct 循环怎么调用工具", top_k=1)
        self.assertEqual(hits[0]["source"], "a.md")
        self.assertGreater(hits[0]["score"], 0)

    def test_chunk_text_overlaps(self):
        text = "一" * 800
        chunks = chunk_text(text, size=300, overlap=60)
        self.assertGreater(len(chunks), 1)
        self.assertTrue(all(len(c) <= 300 for c in chunks))

    def test_memory_roundtrip(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            store = MemoryStore(db_path=Path(tmp) / "mem.db")
            try:
                store.remember("名字", "小明")
                self.assertIn("小明", store.recall("我的名字是什么"))
                self.assertIn("__NO_HIT__", store.recall("完全无关的问题"))
            finally:
                store.conn.close()


if __name__ == "__main__":
    unittest.main(verbosity=2)
