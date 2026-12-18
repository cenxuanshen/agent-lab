"""jobagent API 层冒烟测试：用 Flask test_client，真起应用但只调只读端点。

运行：
    cd jobagent
    python -m unittest discover -s tests -v
"""
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import app as app_module       # noqa: E402  导入即构造 Flask app（用真实只读数据）
import jobadmin                # noqa: E402


class ApiSmokeTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # 真实启动时 app.py 的 __main__ 会调 ensure_base()；test_client 不走 __main__，
        # 这里显式初始化，否则干净 clone（无 resume_base.json）时 _decorate 会 FileNotFoundError
        app_module.resume_admin.ensure_base()
        app_module.app.config["TESTING"] = True
        cls.client = app_module.app.test_client()

    def test_health(self):
        r = self.client.get("/health")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.get_json()["status"], "ok")

    def test_ready(self):
        r = self.client.get("/ready")
        self.assertIn(r.status_code, (200, 503))
        self.assertIn(r.get_json()["status"], ("ready", "not_ready"))

    def test_security_headers(self):
        r = self.client.get("/health")
        self.assertEqual(r.headers.get("X-Content-Type-Options"), "nosniff")
        self.assertEqual(r.headers.get("X-Frame-Options"), "DENY")
        self.assertEqual(r.headers.get("Cache-Control"), "no-store")

    def test_config_redacts_secret(self):
        r = self.client.get("/api/config")
        self.assertEqual(r.status_code, 200)
        s = json.dumps(r.get_json(), ensure_ascii=False)
        # 不应出现完整密钥形态（示例中的占位不是密钥，仅确保结构存在）
        self.assertIn("config", r.get_json())
        self.assertNotIn("abcdefghijklmnopqrstuvwxyz", s)

    def test_providers(self):
        r = self.client.get("/api/providers")
        self.assertEqual(r.status_code, 200)
        self.assertIsInstance(r.get_json(), dict)

    def test_tools_schema(self):
        r = self.client.get("/api/tools")
        self.assertEqual(r.status_code, 200)
        d = r.get_json()
        self.assertGreaterEqual(d["count"], 7)
        self.assertEqual(d["tools"][0]["type"], "function")
        self.assertIn("function", d["tools"][0])

    def test_overview(self):
        r = self.client.get("/api/overview")
        self.assertEqual(r.status_code, 200)
        d = r.get_json()
        for k in ("total", "applied", "avg_match", "top", "tiers"):
            self.assertIn(k, d)
        self.assertGreater(d["total"], 0)

    def test_jobs_list(self):
        r = self.client.get("/api/jobs?limit=50")
        self.assertEqual(r.status_code, 200)
        d = r.get_json()
        self.assertIn("jobs", d)
        self.assertGreater(len(d["jobs"]), 0)
        self.assertIn("skills", d["jobs"][0])

    def test_job_detail(self):
        r = self.client.get("/api/jobs/j1")
        self.assertEqual(r.status_code, 200)
        d = r.get_json()
        self.assertIn("job", d)
        self.assertEqual(d["job"]["id"], "j1")

    def test_job_detail_not_found(self):
        r = self.client.get("/api/jobs/does_not_exist")
        self.assertEqual(r.status_code, 404)
        self.assertIn("error", r.get_json())

    def test_categories(self):
        r = self.client.get("/api/categories")
        self.assertEqual(r.status_code, 200)
        d = r.get_json()
        self.assertIn("categories", d)
        self.assertIsInstance(d["categories"], list)
        self.assertGreater(d["total_jobs"], 0)

    def test_resume_current(self):
        r = self.client.get("/api/resume/current")
        self.assertEqual(r.status_code, 200)
        self.assertIn("exists", r.get_json())

    def test_state(self):
        r = self.client.get("/api/state")
        self.assertEqual(r.status_code, 200)
        self.assertIsInstance(r.get_json(), dict)

    def test_imported_jobs(self):
        r = self.client.get("/api/collect/imported")
        self.assertEqual(r.status_code, 200)
        self.assertIn("jobs", r.get_json())

    def test_match(self):
        r = self.client.post("/api/match", json={"job_id": "j1"})
        self.assertEqual(r.status_code, 200)
        d = r.get_json()
        for k in ("match_ratio", "hit", "missing", "level"):
            self.assertIn(k, d)
        self.assertIsInstance(d["match_ratio"], int)
        self.assertGreaterEqual(d["match_ratio"], 0)
        self.assertLessEqual(d["match_ratio"], 100)

    def test_match_not_found(self):
        r = self.client.post("/api/match", json={"job_id": "no-such-job"})
        self.assertEqual(r.status_code, 404)

    def test_match_requires_json_object(self):
        r = self.client.post("/api/match", data="not-json",
                             content_type="application/json")
        self.assertEqual(r.status_code, 400)
        self.assertIn("error", r.get_json())

    def test_chat(self):
        r = self.client.post("/api/chat", json={"question": "有哪些 Agent 岗位"})
        self.assertEqual(r.status_code, 200)
        d = r.get_json()
        for k in ("answer", "trace", "steps", "tool_calls"):
            self.assertIn(k, d)
        self.assertTrue(d["answer"])

    def test_chat_empty_question(self):
        r = self.client.post("/api/chat", json={"question": ""})
        self.assertEqual(r.status_code, 400)

    def test_chat_too_long(self):
        r = self.client.post("/api/chat", json={"question": "x" * 301})
        self.assertEqual(r.status_code, 400)

    def test_method_not_allowed(self):
        r = self.client.post("/api/overview", json={})
        self.assertEqual(r.status_code, 405)
        self.assertIn("error", r.get_json())

    def test_not_found_handler(self):
        r = self.client.get("/api/no-such-endpoint")
        self.assertEqual(r.status_code, 404)
        self.assertEqual(r.get_json()["code"], "NotFound")

    def test_learn(self):
        r = self.client.post("/api/learn", json={"job_id": "j1"})
        self.assertEqual(r.status_code, 200)
        self.assertIn("phases", r.get_json())

    def test_config_test_rejects_unknown_target(self):
        r = self.client.post("/api/config/test", json={"target": "evil"})
        self.assertEqual(r.status_code, 400)   # 类型化校验错误，规范化 400
        self.assertIn("error", r.get_json())


class ConfigIOTest(unittest.TestCase):
    """配置读写：用临时 .env，不碰真实文件。"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.env_path = Path(self.tmp.name) / ".env"
        self.old_path = jobadmin.ENV_PATH
        jobadmin.ENV_PATH = self.env_path

    def tearDown(self):
        jobadmin.ENV_PATH = self.old_path
        self.tmp.cleanup()

    def test_update_config_reports_restart_needed(self):
        out = jobadmin.update_config({"JOB_CACHE_TTL": "7200"})
        self.assertIn("saved", out)
        self.assertTrue(self.env_path.exists())
        self.assertIn("JOB_CACHE_TTL=7200", self.env_path.read_text(encoding="utf-8"))

    def test_update_config_rejects_unknown_key(self):
        with self.assertRaises(Exception):
            jobadmin.update_config({"EVIL_KEY": "1"})


if __name__ == "__main__":
    unittest.main(verbosity=2)
