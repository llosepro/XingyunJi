# MySQL与关系数据库

## 表、主键、外键和一对多关系

表由行和列组成，主键唯一标识一行，外键让一张表的字段引用另一张表的键。例如 conversations.id 标识会话，messages.conv_id 指向会话，一条会话可对应多条消息。若外键设置 ON DELETE CASCADE，删除父记录也会删除关联子记录。清空消息与删除会话的语义需分开。

## SQL 查询、排序和分页

查询某会话最近 20 条消息可写 SELECT id, role, content FROM messages WHERE conv_id = %s ORDER BY id DESC LIMIT 20。这里 %s 是 PyMySQL 参数占位符，调用 cursor.execute(sql, (cid,)) 传值。界面按时间正序显示时再反转这 20 条。下一页可增加 id < %s，避免大偏移量。

## INNER JOIN 与 LEFT JOIN 的区别

内连接只保留匹配行，左连接保留左表所有行。统计每个会话的消息数，包括空会话：SELECT c.id, COUNT(m.id) AS n FROM conversations c LEFT JOIN messages m ON m.conv_id=c.id GROUP BY c.id。这里用 COUNT(m.id)，因为 COUNT(*) 对没有匹配消息的左表行也会计数。

## WHERE、GROUP BY、HAVING 和 NULL

WHERE 先过滤明细行，GROUP BY 再分组，HAVING 过滤聚合结果。例如 SELECT conv_id, COUNT(*) AS n FROM messages WHERE role='user' GROUP BY conv_id HAVING COUNT(*) >= 5。判断空值用 IS NULL，空字符串与 NULL 含义不同。COUNT(列名) 忽略 NULL。

## 索引是什么，为什么查询慢

常见 InnoDB 索引采用 B+ 树。对 WHERE conv_id=? ORDER BY id 的查询，联合索引 (conv_id,id) 可帮助按会话定位并有序读取。只查 id 时不要想当然认为这个联合索引一定高效。用 EXPLAIN 看实际选择的 key、估算行数和排序情况。索引会占空间并增加写入成本。

## 数据库事务、ACID 与回滚

原子性指一起成功或一起失败；一致性指事务保持数据约束；隔离性限制并发事务相互影响；持久性要求提交结果可靠保存。保存问答时，用同一连接开启事务，插入提问、回答并更新标题，然后提交。异常时回滚。每条 SQL 单独自动提交会留下半轮记录。

## MySQL 连接失败与错误码

2003 常表示无法与目标主机端口建立连接，先核对连接发起方、主机和端口。1045 通常是账户认证或来源授权问题。1049 表示目标数据库不存在。1146 表示找不到表。SELECT 1 可以验证连接并执行简单查询，不能证明业务表齐全或有写入权限。不要把密码贴进日志。

## 数据库设计与范式

第一范式强调单个字段存放单一值。第二范式消除非主属性对候选键一部分的依赖。第三范式进一步约束非主属性的传递依赖。例如选课表用学生编号和课程编号组成主键，学生姓名只依赖学生编号，应放学生表。成绩依赖两者，适合留在选课表。
