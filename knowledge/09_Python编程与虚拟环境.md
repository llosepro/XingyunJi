# Python编程与虚拟环境

## 列表、元组、字典和集合

list 有序且可修改，tuple 是不可变序列，dict 按键访问值，set 用于去重与成员判断。例如统计字符频率可用 counts[ch] = counts.get(ch, 0) + 1。空集合写 set()，空花括号 {} 是字典。集合迭代顺序不应作为业务顺序。

## 赋值、浅拷贝与深拷贝

Python 的 b=a 让两个名字引用同一对象。若 a=[[1],[2]]，b=a.copy() 只复制外层列表，b[0].append(3) 也会改变 a[0]。需要独立嵌套对象时考虑 copy.deepcopy(a)。比较值是否相等用 ==，判断是否同一对象用 is，例如 x is None。

## 函数默认参数与可变对象

默认参数表达式在函数定义时求值。写 def add(x, items=[]) 会让省略参数的多次调用共用一个列表。常用写法如下。

```python
def add(x, items=None):
    if items is None:
        items = []
    items.append(x)
    return items
```

## 虚拟环境 venv、pip 与找不到模块

ModuleNotFoundError 常见原因是给另一个解释器安装了包。先用 python -c "import sys; print(sys.executable)" 查看解释器，再用 python -m pip show PyMySQL 查包。Windows 项目可直接运行 .\.venv\Scripts\python.exe -m pip install -r requirements.txt。迁移到新电脑通常应重建虚拟环境，安装名 PyMySQL 对应导入名 pymysql。

## 文件路径与中文乱码

相对路径从当前工作目录解析，双击和命令行启动时目录可能不同。脚本内可用 Path(__file__).resolve().parent / 'knowledge' 定位同目录资源。乱码先确认原文件编码，再选择 encoding='utf-8'、'utf-8-sig' 或实际编码。不要用忽略错误的方式覆盖原文件，以免丢字。

## 异常处理与调试 Traceback

先看回溯最后一行的异常类型和消息，再向上找自己的文件与行号。KeyError 常见于字典缺键，IndexError 常见于下标越界，TypeError 常见于参数或类型不匹配。捕获具体异常并记录上下文。用 with 管理文件，保证异常时也关闭资源。

## 迭代器、生成器与 yield

生成器函数遇到 yield 返回一个值并暂停，下一次迭代时从暂停处继续。适合逐行处理大文件或逐段返回模型输出。生成器通常只能消费一遍；如果先用 list(generator) 打印调试，再遍历原生成器就没有数据了。流式处理不要在最前面一次性收集全部结果。
