"""单轮工具调度。每轮最多一个资料工具，R1 重答复用已有结果。"""
import assistant_tools as tools
import intent_router
import search_agent


LABELS = {"web": "联网搜索", "knowledge": "本地知识库", "clock": "本机时钟",
          "calculator": "计算器", "memory": "当前任务记忆"}


def run(plan, history, summary, database, cid):
    """白名单由服务端维护。模型不能指定数据库会话、可执行文件或任意函数。"""
    name, query = plan.source, plan.query
    if name == "web":
        if not query or intent_router._PRIVATE.search(query) or intent_router._NO_WEB.search(query):
            return tools.Result("请提供不含私人信息的公开搜索词。", ok=False)
        return (yield from search_agent.run(query))
    if name == "memory":
        return tools.memory(query, history, summary, database, cid)
    if name == "clock":
        return tools.clock(query)
    if name == "calculator":
        return tools.calculate(query)
    if name == "knowledge":
        return tools.knowledge(query)
    raise ValueError("未注册的工具")


def execute(plan, history, summary, database, cid):
    """非流式调用也使用相同的权限检查和查询次数限制。"""
    steps = run(plan, history, summary, database, cid)
    try:
        while True:
            next(steps)
    except StopIteration as done:
        return done.value
