"""分步执行通过实际聊天入口，隔离模型、外网和用户记录。"""
import json
import unittest
from unittest.mock import AsyncMock, patch

import fastapi_server as api
import task_planner as planner


class Planner(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.db = self.enterContext(patch.object(api, "db"))
        self.db.read_personality.return_value = ({}, [])
        self.db.get_conversation.return_value = {}
        self.chat = self.enterContext(patch.object(api.replies, "chat_chunks"))
        self.enterContext(patch.object(api.core, "web_search", side_effect=AssertionError("联网")))
        self.history = []

    async def ask(self, q, model="fast"):
        req = AsyncMock()
        req.json.return_value = dict(mode="auto", question=q, history=self.history,
                                     model=model, conv_id="test")
        response = await api.api_chat_stream(req)
        events = [json.loads(frame[6:]) async for frame in response.body_iterator]
        d = events[-1]
        self.assertEqual(d["type"], "done", d)
        self.assertEqual(d["tool"]["name"], "planner")
        self.assertEqual(self.db.save_turn.call_args.args[2], d["answer"])
        self.history.append(dict(user=q, ai=d["answer"], model=d["model"]))
        return d

    async def test_exact_chain(self):
        d = await self.ask("先算1/3，再乘3，最后加1")
        self.assertIn(" = 2", d["answer"])
        self.assertIsNone(d["model"])
        self.chat.assert_not_called()

    async def test_initial_number_chain(self):
        await self.ask("每次一步，先算10，再减去2")
        self.assertIn(" = 8", (await self.ask("继续"))["answer"])
        self.chat.assert_not_called()

    async def test_progress(self):
        first = await self.ask("每次一步，先算12+3，再乘4，最后减7")
        self.assertNotIn(" = 60", first["answer"])
        self.history[-1]["ai"] = "【第1/3步】\n12+3 = 999"
        self.assertIn(" = 60", (await self.ask("继续"))["answer"])
        self.assertIn(" = 53", (await self.ask("下一步"))["answer"])
        self.assertIn("已经完成", (await self.ask("继续"))["answer"])
        self.chat.assert_not_called()

    async def test_division(self):
        d = await self.ask("先算12+3再除以0最后加7")
        self.assertFalse(d["tool"]["ok"])
        self.assertNotIn("第3/", d["answer"])

    async def test_mixed(self):
        self.chat.return_value = ["比100大36。"]
        d = await self.ask("先算17×8，再比较结果和100")
        self.assertIn("136", self.chat.call_args.args[1][-1]["content"])
        self.assertIn("大36", d["answer"])
        self.db.save_turn.assert_called_once()

    async def test_step_failure(self):
        self.chat.side_effect = [["递归是函数调用自身。"], RuntimeError("中断")]
        d = await self.ask("先讲递归，再举例，最后出一道题")
        self.assertFalse(d["tool"]["ok"])
        self.assertIn("函数调用自身",d["answer"])
        self.assertNotIn("第3/",d["answer"])

    async def test_resume_batch(self):
        self.chat.side_effect = [["递归是函数调用自身。"], RuntimeError("中断"),
                                 ["例如求阶乘。"], ["如何写递归出口？"]]
        await self.ask("先讲递归，再举例，最后出一道题")
        d = await self.ask("重试这一步")
        self.assertTrue(d["tool"]["ok"])
        self.assertTrue(d["answer"].startswith("【第2/3步】"))
        self.assertIn("第3/3步", d["answer"])
        self.assertIn("函数调用自身", self.chat.call_args_list[2].args[1][-1]["content"])
        self.assertEqual(self.chat.call_count, 4)
        self.assertIsNone(planner.prepare("重试", self.history))

    async def test_resume_staged(self):
        self.chat.side_effect = [RuntimeError("中断"), RuntimeError("中断"),
                                 ["递归是函数调用自身。"], ["例如求阶乘。"]]
        await self.ask("一次一步，先讲递归，再举例")
        self.assertIsNone(planner.prepare("继续", self.history))
        self.assertIsNone(planner.prepare("重试", self.history + [dict(user="换个话题",ai="好")]))
        await self.ask("重试")
        d = await self.ask("重试这一步")
        self.assertNotIn("第2/2步", d["answer"])
        self.assertIn("阶乘", (await self.ask("继续"))["answer"])

    async def test_retry(self):
        self.chat.side_effect = [["[[NEED_R1]]"],["函数调用自身。"],["例如求阶乘。"]]
        d = await self.ask("先讲递归，再举例", "auto")
        self.assertNotIn("NEED_R1", d["answer"])
        self.assertEqual(d["model"],api.core.MODEL)
        self.assertEqual(self.chat.call_count,3)

    async def test_no_answer(self):
        self.chat.side_effect = [["栈是后进先出。"],["判断题：栈是后进先出吗？\n答案：是。"]]
        d = await self.ask("先讲栈，再出一道判断题，不给答案")
        self.assertIn("判断题", d["answer"])
        self.assertNotIn("答案", d["answer"])

    async def test_reference_missing(self):
        with patch.object(planner.tools,"knowledge",return_value=planner.tools.Result(ok=False)):
            d = await self.ask("先查知识库里的递归，再举例")
            self.assertFalse(d["tool"]["ok"])
            self.chat.assert_not_called()

    def test_scopes(self):
        for text in ["你好","先吃饭，再睡觉","先联网查天气，再总结","帮我翻译：先讲栈，再举例",
                     "先介绍指针，再举例，只输出代码","先讲密码，再给建议","先算1+2，再加1，再加2，再加3，再加4，再加5"]:
            self.assertIsNone(planner.parse(text),text)
        self.assertIsNone(planner.prepare("继续",[dict(user="换个话题", ai="好")]))
        self.assertIsNone(planner.prepare("继续",[dict(user="一次一步，先讲栈，再举例", ai="【第2/2步】")]))
        self.assertIsNone(planner.prepare("继续",[dict(user="一次一步，先讲栈，再举例", ai="【第1/2步】【本步未完成】")]))

    def test_templates(self):
        for q in ["帮我制定一份七天Python学习计划","帮我拆解这个项目","第一步：讲递归，第二步：举例，第三步：出题"]:
            self.assertEqual(len(planner.parse(q).steps),3)

    def test_examples(self):
        for topic, out in [("栈","蓝盘、白盘、红盘"), ("队列","小李、小张、小王")]:
            task = planner.parse(f"先解释{topic}，再举一个生活中的例子")
            self.assertIn(out, planner.sequence_example(task,1).answer)


    async def test_calendar(self):
        self.chat.side_effect = [["练习输入输出。"], ["练习分支。"], ["练习循环。"]]
        d = await self.ask("帮我制定3天的C++学习计划，每天30分钟，每步不超过70字")
        self.assertEqual(d["answer"].count("30分钟"), 3)
        self.assertEqual(self.chat.call_count, 3)

    def test_limits(self):
        task = planner.parse("帮我制定三天学习计划，每天30分钟，每步不超过70字")
        self.assertTrue(task.daily)
        for bad in ("讲30分钟，再练20分钟", "例"*71):
            self.assertFalse(planner.validate_step(task, task.steps[0], bad))
        self.assertFalse(planner.parse("帮我制定十二天学习计划").daily)
