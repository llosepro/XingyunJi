"""验证任务隔离、跨任务默认值、情绪恢复以及偏好写入失败。"""
import json
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

import db
import emotion
import fastapi_server as server
import memory


class MoodTests(unittest.TestCase):
    def test_recover(self):
        h = [{"user": "你好笨"}, {"user": "傻逼吧"}]
        self.assertEqual(emotion.mood(h, "你还委屈吗").level, -2)
        for q in ("好啦好啦，别生气啦", "摸摸头", "对不起啊云云", "刚才开玩笑的", "抱抱你"):
            self.assertEqual(emotion.mood(h, q).level, 0, q)
        self.assertEqual(emotion.mood(h, "你真棒").level, 1)
        self.assertEqual(emotion.mood(h, "重置情绪").level, 0)
        self.assertEqual(emotion.mood(h + [{"user":"嗯"}, {"user":"好"}], "你生气吗").level, 0)

    def test_expiry_and_self_blame(self):
        self.assertEqual(emotion.mood([{"user":"你好笨","created_at":1}],"你委屈吗",1800002).level,0)
        self.assertEqual(emotion.mood([{"user":"你真棒"}],"我好笨").level,0)
        for text in ["你写的程序有错误", "他骂我笨蛋", "笨蛋是什么意思", "翻译对不起"]:
            self.assertEqual(emotion.event(text),"")

    def test_adjust_style(self):
        h = [dict(user="再简短一点"), dict(user="简洁点")]
        self.assertIn("一两句", memory.style({}, h))
        self.assertNotIn("一两句", memory.style(dict(tone="温柔"), h))
        self.assertFalse(memory.style({}, h[:1]))

    def test_only_current_feedback(self):
        conn = MagicMock()
        cursor = conn.cursor.return_value.__enter__.return_value
        cursor.fetchall.side_effect = [[dict(pref_key="tone",pref_value='"温柔"')],[dict(feedback="简洁点")]]
        with patch.object(db,"get_conn",return_value=conn):
            settings, history = db.read_personality("abc")
        self.assertEqual(settings,{"tone":"温柔"})
        self.assertEqual(history,[{"user":"简洁点"}])
        sql, args = cursor.execute.call_args.args
        self.assertEqual(args,("abc",))
        self.assertIn("conv_id=%s",sql)
        self.assertIn("LIMIT 40",sql)

    def test_transaction(self):
        conn = MagicMock()
        cursor = conn.cursor.return_value.__enter__.return_value
        cursor.execute.side_effect = [1,1,RuntimeError()]
        with patch.object(db, "get_conn", return_value=conn), self.assertRaises(RuntimeError):
            db.save_turn("a","问","答",None,None,"标题",None,defaults={"name":"主人"})
        self.assertIn("assistant_defaults",cursor.execute.call_args.args[0])
        conn.rollback.assert_called_once()
        conn.commit.assert_not_called()


class Chat(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.profile = {}
        self.notes = {}
        self.turns = {}
        self.store = self.enterContext(patch.object(server, "db"))
        self.store.read_personality.side_effect = lambda cid: (dict(self.profile),self.turns.get(cid, [])[-40:])
        self.store.get_conversation.side_effect = lambda cid: {"persona_note":self.notes.get(cid)}
        def save(cid, q, a, thinking, model, title, note, *, defaults=None):
            if note is not None:
                self.notes[cid] = note
            for k,v in (defaults or {}).items():
                if v is None:
                    self.profile.pop(k,None)
                else:
                    self.profile[k] = v
        self.store.save_turn.side_effect = save
        self.chat = self.enterContext(patch.object(server.replies,"chat_chunks",return_value=["收到。"]))

    async def ask(self,q,cid="a"):
        req=AsyncMock()
        history=self.turns.setdefault(cid,[])
        req.json.return_value=dict(question=q,conv_id=cid,history=history[-6:])
        response=await server.api_chat_stream(req)
        events=[json.loads(frame[6:]) async for frame in response.body_iterator]
        final=events[-1]
        self.assertEqual(final["type"],"done",events)
        if final["saved"]:
            history.append(dict(user=q,ai=final["answer"]))
        return final

    async def test_global(self):
        await self.ask("所有任务都叫我主人，每句话后面加个喵")
        self.assertEqual(self.profile,dict(name="主人",each=True,ending="喵"))
        self.assertEqual((await self.ask("你好","b"))["answer"],"收到喵。")
        self.assertFalse(self.notes.get("b"))
        self.assertIn("主人",self.chat.call_args.args[1][0]["content"])
        await self.ask("叫我队长","b")
        self.assertIn("队长",(await self.ask("你真棒","b"))["answer"])
        self.assertIn("主人",(await self.ask("你真棒","a"))["answer"])
        self.assertIn("主人",(await self.ask("查看全局偏好"))["answer"])
        await self.ask("清空全局偏好")
        self.assertFalse(self.profile)
        self.assertEqual((await self.ask("你好","b"))["answer"],"收到。")
        self.assertIn("队长",self.chat.call_args.args[1][0]["content"])
        self.assertNotIn("主人",str(self.chat.call_args.args[1]))

    async def test_scope(self):
        await self.ask("你好笨")
        self.assertIn("委屈",(await self.ask("你还生气吗"))["answer"])
        self.assertEqual((await self.ask("你还生气吗","b"))["mood"],"平静")
        self.assertIn("不委屈",(await self.ask("对不起，摸摸头"))["answer"])
        self.assertEqual((await self.ask("你真棒"))["mood"],"雀跃")
        self.chat.assert_not_called()

    async def test_failures(self):
        self.store.save_turn.side_effect = RuntimeError("模拟事务失败")
        result=await self.ask("所有任务都叫我主人")
        self.assertFalse(result["saved"])
        self.assertIn("失败",result["answer"])
        self.store.read_personality.side_effect = OSError()
        self.assertIn("无法读写",(await self.ask("查看全局偏好"))["answer"])

    async def test_tone(self):
        await self.ask("全局设置：语气温柔")
        await self.ask("你好","b")
        self.assertIn("语气柔和", self.chat.call_args.args[1][0]["content"])

    async def test_persistent_feedback(self):
        self.turns["a"] = [dict(user="简短点"),dict(user="说重点")] + [dict(user="好")]*12
        await self.ask("你好")
        self.assertIn("一两句",self.chat.call_args.args[1][0]["content"])
        self.assertIn("优先用一两句话说清重点",self.chat.call_args.args[1][0]["content"])
        await self.ask("你好","b")
        self.assertNotIn("优先用一两句话说清重点",self.chat.call_args.args[1][0]["content"])
