"""jobagent 核心逻辑单测：全部离线、零网络、不碰真实岗位库与简历底座。

运行：
    cd jobagent
    python -m unittest discover -s tests -v
"""
import importlib.util
import json
import sys
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def _load_local_tools():
    """按绝对路径加载 jobagent/tools.py，避开与 studyagent.tools 的同名抢占。

    test_api 导入 app 时，hunter 会通过 importlib 加载引擎并把 studyagent 的
    tools 包放进 sys.modules；这里必须绕开它。
    """
    spec = importlib.util.spec_from_file_location("jobagent_tools", ROOT / "tools.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


from providers.base import Job                      # noqa: E402
from providers.cache import TTLCache, cached_search  # noqa: E402
from providers.local import LocalProvider           # noqa: E402
from providers.registry import ProviderRegistry     # noqa: E402
import categories                                    # noqa: E402
import tailor                                        # noqa: E402
tools = _load_local_tools()                          # noqa: E402
from job_config import Settings                      # noqa: E402
from job_errors import ConfigError, ValidationError  # noqa: E402
from job_service import JobService                   # noqa: E402


def sample_job(**kw):
    base = {
        "id": "t1", "company": "测试公司", "title": "AI Agent 开发实习生",
        "city": "北京", "skills": ["Python", "Agent", "RAG"], "tier": "A",
    }
    base.update(kw)
    return base


class JobSchemaTest(unittest.TestCase):
    def test_from_local_preserves_source_and_id(self):
        j = Job.from_local({"id": "m_9", "company": "X", "source": "manual",
                            "skills": ["Python", "RAG"]})
        self.assertEqual(j.raw_id, "m_9")
        self.assertEqual(j.source, "manual")
        self.assertEqual(j.skills, ("Python", "RAG"))

    def test_from_local_defaults_to_local_source(self):
        j = Job.from_local({"company": "X", "title": "Y"})
        self.assertEqual(j.source, "local")

    def test_from_jsearch_maps_salary_and_skills(self):
        j = Job.from_jsearch({
            "employer_name": "Acme", "job_title": "AI Engineer",
            "job_city": "Remote", "job_min_salary": 100, "job_max_salary": 200,
            "job_required_skills": "Python, LLM, RAG",
            "job_apply_link": "https://example.com/apply",
        })
        self.assertEqual(j.source, "jsearch")
        self.assertEqual(j.pay, "100-200")
        self.assertEqual(j.skills, ("Python", "LLM", "RAG"))
        self.assertEqual(j.url, "https://example.com/apply")
        self.assertEqual(j.deadline, "未标注")   # JSearch 无截止日期，不编造

    def test_searchable_text_lowercase(self):
        j = Job.from_local({"company": "OpenAI", "title": "Engineer",
                            "skills": ["Python"]})
        t = j.searchable_text()
        self.assertIn("openai", t)
        self.assertIn("python", t)


class ConfigTest(unittest.TestCase):
    def _env(self, **kw):
        import os
        old = {}
        keys = ["JOB_PROVIDERS", "HTTP_TIMEOUT", "JOB_CACHE_TTL",
                "HTTP_MAX_RETRIES", "RAPIDAPI_KEY"]
        for k in keys:
            old[k] = os.environ.get(k)
        for k, v in kw.items():
            os.environ[k] = v
        return old

    def _restore(self, old):
        import os
        for k, v in old.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v

    def test_redacted_hides_key(self):
        s = Settings(rapidapi_key="abcdefghijklmnop", rapidapi_host="h",
                     jsearch_base_url="u", cache_ttl=100, http_timeout=10,
                     max_retries=2, enabled_providers=("local", "jsearch"))
        d = s.redacted()
        self.assertNotIn("abcdefghijklmnop", str(d))
        self.assertIn("***", d["rapidapi_key"])
        self.assertTrue(d["has_remote"])

    def test_unknown_provider_rejected(self):
        old = self._env(JOB_PROVIDERS="local,evil")
        try:
            with self.assertRaises(ConfigError):
                Settings.from_env()
        finally:
            self._restore(old)

    def test_empty_providers_rejected(self):
        old = self._env(JOB_PROVIDERS="")
        try:
            with self.assertRaises(ConfigError):
                Settings.from_env()
        finally:
            self._restore(old)

    def test_bad_timeout_rejected(self):
        old = self._env(HTTP_TIMEOUT="abc")
        try:
            with self.assertRaises(ConfigError):
                Settings.from_env()
        finally:
            self._restore(old)


class ValidationTest(unittest.TestCase):
    def test_rejects_long_query(self):
        with self.assertRaises(ValidationError):
            JobService.validate("x" * 101, "", "", 5)

    def test_rejects_bad_tier(self):
        with self.assertRaises(ValidationError):
            JobService.validate("", "", "C", 5)

    def test_rejects_bad_limit(self):
        with self.assertRaises(ValidationError):
            JobService.validate("", "", "", 0)

    def test_accepts_valid(self):
        JobService.validate("Agent", "北京", "S", 5)


class CacheTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.cache = TTLCache(ttl=3600, root=Path(self.tmp.name))

    def tearDown(self):
        self.tmp.cleanup()

    def test_set_get_roundtrip(self):
        key = TTLCache.make_key("local", " Agent ", " 北京 ", 5)
        self.cache.set(key, [Job.from_local(sample_job())])
        got = self.cache.get(key)
        self.assertEqual(len(got), 1)
        self.assertEqual(got[0].company, "测试公司")

    def test_expired_entry_is_dropped(self):
        key = TTLCache.make_key("local", "", "", 5)
        self.cache.set(key, [Job.from_local(sample_job())])
        import time
        p = next(Path(self.tmp.name).glob("*.json"))
        payload = json.loads(p.read_text(encoding="utf-8"))
        payload["ts"] = time.time() - 9999
        p.write_text(json.dumps(payload), encoding="utf-8")
        self.assertIsNone(self.cache.get(key))
        self.assertFalse(p.exists())

    def test_key_normalizes_case_and_space(self):
        a = TTLCache.make_key("local", " Agent ", " BJ ", 5)
        b = TTLCache.make_key("local", "agent", "bj", 5)
        self.assertEqual(a, b)

    def test_cached_search_hits_after_first_call(self):
        class FakeProvider:
            name = "fake"
            calls = 0

            def search(self, query, city, limit):
                self.calls += 1
                return [Job.from_local(sample_job())]

        p = FakeProvider()
        cached_search(self.cache, p, "Agent", "北京", 5)
        _, hit = cached_search(self.cache, p, "Agent", "北京", 5)
        self.assertTrue(hit)
        self.assertEqual(p.calls, 1)

    def test_invalidate_clears_all(self):
        self.cache.set("a", [Job.from_local(sample_job())])
        self.cache.invalidate()
        self.assertIsNone(self.cache.get("a"))


class LocalProviderTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "jobs.json"
        self.path.write_text(json.dumps({"jobs": [
            sample_job(id="1", company="Aaaa", title="Agent 开发", city="北京", skills=["Agent"]),
            sample_job(id="2", company="Bbbb", title="RAG 工程师", city="上海", skills=["RAG"]),
        ]}, ensure_ascii=False), encoding="utf-8")
        self.provider = LocalProvider(self.path)

    def tearDown(self):
        self.tmp.cleanup()

    def test_search_by_city(self):
        self.assertEqual(len(self.provider.search("", "北京", 10)), 1)

    def test_search_by_keyword(self):
        self.assertEqual(len(self.provider.search("Agent", "", 10)), 1)

    def test_limit_respected(self):
        self.assertEqual(len(self.provider.search("", "", 1)), 1)

    def test_missing_file_returns_empty(self):
        self.assertEqual(LocalProvider(Path(self.tmp.name) / "nope.json").search("", "", 5), [])


class ProviderRegistryTest(unittest.TestCase):
    @staticmethod
    def _settings(providers=("local",)):
        return Settings(rapidapi_key="", rapidapi_host="h",
                        jsearch_base_url="u", cache_ttl=3600, http_timeout=10,
                        max_retries=1, enabled_providers=providers)

    def test_dedupe_by_company_and_title(self):
        a = Job.from_local(sample_job(company="X", title="Y"))
        b = Job.from_local(sample_job(company=" x ", title=" y "))
        self.assertEqual(len(ProviderRegistry.dedupe([a, b])), 1)

    def test_never_raises_on_all_providers_failing(self):
        class Boom:
            name = "boom"

            def search(self, *a):
                raise RuntimeError("network down")

        reg = ProviderRegistry(self._settings())
        reg._providers = {"boom": Boom()}
        reg.settings = Settings(rapidapi_key="", rapidapi_host="h",
                               jsearch_base_url="u", cache_ttl=3600,
                               http_timeout=10, max_retries=1,
                               enabled_providers=("boom",))
        out = reg.search("x", "", 5)
        self.assertTrue(out.degraded)
        self.assertEqual(out.jobs, [])
        self.assertTrue(out.errors)


class MatchTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "resume.json"
        self.base = {
            "name": "测试", "target": "AI Agent 开发实习生",
            "contact": {"phone": "13800000000", "email": "test@example.com",
                        "school": "测试大学", "city": "北京"},
            "education": {"school": "测试大学", "major": "计算机", "date": "2024-2028"},
            "skills": [{"label": "核心技能", "skills": ["Python", "Java", "Agent", "RAG"]}],
            "projects": [{
                "title": "StudyAgent", "sub_skills": ["MCP", "Function Calling"],
                "bullets": [{"text": "实现 Agent Loop", "skills": ["Agent Loop", "SQLite"]}],
            }],
            "summary": [], "opensource": [],
        }
        self.path.write_text(json.dumps(self.base, ensure_ascii=False), encoding="utf-8")

    def tearDown(self):
        self.tmp.cleanup()

    def test_collect_skills_includes_all_sections(self):
        skills = tailor.collect_skills(self.base)
        for s in ("Python", "Java", "Agent", "RAG", "MCP", "Function Calling", "Agent Loop", "SQLite"):
            self.assertIn(s, skills)

    def test_match_only_ratio(self):
        m = tailor.match_only(sample_job(skills=["Python", "Agent", "RAG", "缺失技能"]), self.path)
        self.assertEqual(m.ratio, 75)          # 3/4
        self.assertEqual(set(m.hit), {"Python", "Agent", "RAG"})
        self.assertEqual(m.missing, ["缺失技能"])

    def test_match_only_empty_required(self):
        m = tailor.match_only(sample_job(skills=[]), self.path)
        self.assertEqual(m.ratio, 0)
        self.assertEqual(m.missing, [])

    def test_tailor_never_invents_skills(self):
        # 用结构完整的脱敏模板，避免渲染阶段因精简底座缺字段而中断
        full = ROOT / "data" / "resume_base.example.json"
        fake = "不存在的技术"
        r = tailor.tailor(sample_job(skills=["Python", fake]), full)
        # 缺口只应记录在 missing / _meta，绝不能写进简历正文
        self.assertIn(fake, r.missing)
        for section in ("skills", "projects", "summary", "opensource"):
            self.assertNotIn(fake, json.dumps(r.data.get(section, []), ensure_ascii=False))
        self.assertTrue(r.data["_meta"]["no_fabrication"])


class CategoriesTest(unittest.TestCase):
    def test_agent_job_tagged(self):
        d = categories.classify(sample_job())
        self.assertIn("Agent 开发", d)

    def test_backend_keywords_not_overbroad(self):
        d = categories.classify({"title": "Java 开发", "skills": ["Java", "Go"], "note": ""})
        self.assertNotIn("后端开发", d)

    def test_always_at_least_one_direction(self):
        self.assertEqual(len(categories.classify({"title": "未知岗位"})), 1)


class DaysLeftTest(unittest.TestCase):
    def test_days_left(self):
        d = (tools.TODAY + timedelta(days=7)).isoformat()
        self.assertEqual(tools.days_left(d), 7)

    def test_no_deadline(self):
        self.assertIsNone(tools.days_left("未标注"))
        self.assertIsNone(tools.days_left(""))

    def test_past_deadline(self):
        d = (tools.TODAY - timedelta(days=3)).isoformat()
        self.assertEqual(tools.days_left(d), -3)

    def test_invalid_date(self):
        self.assertIsNone(tools.days_left("not-a-date"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
