# Windows与Linux常用操作

## 命令行查看当前目录和文件

PowerShell 用 Get-Location 查看当前目录，Get-ChildItem -Force 列出文件，Set-Location -LiteralPath 'D:\我的项目' 切换目录。Linux 用 pwd、ls -la、cd。路径含空格要正确引用。运行脚本找不到配置时先检查当前工作目录和文件实际位置。

## 环境变量 PATH 与命令找不到

PATH 是查找可执行程序的目录列表。Windows PowerShell 用 Get-Command python -All 查看候选命令，Linux 用 command -v python3。IDE、终端和系统服务可能使用不同的环境变量。已打开的终端可能仍保留旧值，重新打开后再次确认实际解释器路径。

## 查看进程与资源占用

Windows 任务管理器可以按 CPU、内存、磁盘或 GPU 排序。PowerShell 用 Get-Process -Id 进程号 查看对应程序。Linux 中 top 显示动态占用，ps -ef 列出进程，df -h 看文件系统可用容量，du -sh 目录名 看目录体积。区分内存耗尽和硬盘空间不足。

## 查看日志与筛选报错

PowerShell 的 Get-Content .\app.log -Tail 50 查看最后 50 行，加 -Wait 持续观察。Select-String -Path .\app.log -Pattern 'ERROR' 查找报错。Linux 对应 tail -n 50、tail -f 和 grep。按时间对齐前端请求和后端日志，先找第一处异常，后续报错可能是连锁反应。

## 文件权限与访问被拒绝

Linux 权限分为所有者、所属组和其他用户，r、w、x 表示读、写、执行，目录的 x 意味着可以穿越该目录。Windows 可在文件属性的安全页查看访问权限。服务账户可能与登录账户不同。遇到访问被拒绝时先确认进程身份、目标路径和具体操作。

## 换行符、文本编码与脚本跨平台

Windows 文本常用 CRLF，Linux 常用 LF。脚本第一行末尾多出的回车可能使 Linux 找不到解释器。UTF-8 BOM 是文件开头的编码标记，某些读取方式会把它当成首字符。遇到首列字段名异常时检查文件开头。转换编码或换行前先保留原文件。
