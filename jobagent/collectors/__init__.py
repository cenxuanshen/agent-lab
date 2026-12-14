"""招聘数据采集器：把外部岗位数据规范化后合并进本地岗位库。

合规原则：
1. 默认只启用「手动导入」——用户自己复制的 JD，零风险。
2. RSS/API 采集必须用户自己提供 Key。
3. 站点抓取（CDP）默认关闭，必须显式开启，并强制低频、限速、单用户使用。
4. 所有采集结果本地落盘、去重，不自动对外发送。
"""
from .manual import import_text, import_json, import_pasted_jd
from .store import merge_jobs

__all__ = ["import_text", "import_json", "import_pasted_jd", "merge_jobs"]
