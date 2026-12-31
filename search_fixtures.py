"""离线搜索样本，使用保留域名避免引用真实站点。"""
from datetime import date


def pages(topic="虚拟币市场", detail="有效资料"):
    return [{"name":topic + "日报", "snippet":f"{topic}{detail}，不同时间点的数据需要分开看。",
             "url":"https://first.example/report", "datePublished":date.today().isoformat()},
            {"name":topic + "观察", "snippet":f"第二家独立站点发布了{topic}的详细资料和统计。",
             "url":"https://second.example/news", "datePublished":date.today().isoformat()}]
