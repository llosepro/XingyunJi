# ===========================================================================
# 星云纪本地助手 - MySQL 一键初始化
# 作用：用 root 连接本机 MySQL -> 建 xingyunji 库 -> 建专用账号 xingyunji
#       -> 写 db_config.json -> 调用 db.py 建表
# 密码只在本机窗口输入，不经过网络/对话；生成的专用账号仅能访问 xingyunji 库。
# ===========================================================================
$ErrorActionPreference = 'Stop'
try { [Console]::OutputEncoding = [System.Text.Encoding]::UTF8 } catch {}

$dir = $PSScriptRoot
if (-not $dir) { throw "请从脚本文件运行数据库初始化。" }
$dbName  = 'xingyunji'
$appUser = 'xingyunji'
$cfgPath = Join-Path $dir 'db_config.json'
$pyExe   = Join-Path $dir '.venv\Scripts\python.exe'

function Find-MySql {
    $c = Get-Command mysql.exe -CommandType Application -ErrorAction SilentlyContinue
    if ($c) { return $c.Source }
    $install = Join-Path $env:ProgramFiles 'MySQL'
    $client = Get-ChildItem -Path (Join-Path $install 'MySQL Server *\bin\mysql.exe') -File -ErrorAction SilentlyContinue |
        Sort-Object FullName | Select-Object -First 1
    if ($client) { return $client.FullName }
    return $null
}

# 生成临时 [client] 配置文件，避免密码出现在命令行参数/进程列表里
function New-DefaultsFile {
    param([string]$User, [string]$Password)
    $safePwd = $Password -replace '\\', '\\' -replace '"', '\"'
    $path = Join-Path $env:TEMP ("xyj_my_" + [guid]::NewGuid().ToString('N') + ".ini")
    $lines = @(
        '[client]',
        "user=$User",
        'host=127.0.0.1',
        'port=3306',
        "password=`"$safePwd`"",
        'default-character-set=utf8mb4'
    )
    [IO.File]::WriteAllLines($path, $lines, (New-Object System.Text.UTF8Encoding($false)))
    return $path
}

function New-RandomPassword {
    $chars = 'abcdefghijkmnpqrstuvwxyzABCDEFGHJKLMNPQRSTUVWXYZ23456789'
    $bytes = New-Object byte[] 28
    $rng = [System.Security.Cryptography.RandomNumberGenerator]::Create()
    $rng.GetBytes($bytes)
    $sb = New-Object System.Text.StringBuilder
    foreach ($b in $bytes) { [void]$sb.Append($chars[$b % $chars.Length]) }
    $rng.Dispose()
    return $sb.ToString()
}

$mysql = Find-MySql
if (-not $mysql) {
    Write-Host "[X] 没有找到 mysql.exe，请确认 MySQL 已安装。" -ForegroundColor Red
    Read-Host '按回车退出'; exit 1
}
Write-Host "使用客户端: $mysql" -ForegroundColor DarkGray

$rootCnf = $null
$rootOk = $false
$rootPwd = $null
try {
    for ($attempt = 1; $attempt -le 3; $attempt++) {
        Write-Host ""
        $sec = Read-Host "请输入 MySQL root 密码（输入时不显示）" -AsSecureString
        $bstr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($sec)
        try { $rootPwd = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($bstr) }
        finally { [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($bstr) | Out-Null }

        $rootCnf = New-DefaultsFile -User 'root' -Password $rootPwd
        $ver = & $mysql --defaults-extra-file="$rootCnf" -N -e "SELECT VERSION();" 2>&1
        if ($LASTEXITCODE -eq 0) {
            Write-Host "[OK] root 连接成功，MySQL 版本: $ver" -ForegroundColor Green
            $rootOk = $true
            break
        }
        Write-Host "[!] 连接失败: $ver" -ForegroundColor Yellow
        Remove-Item $rootCnf -Force -ErrorAction SilentlyContinue
        $rootCnf = $null
        $rootPwd = $null
        if ($attempt -eq 3) {
            Write-Host "[X] 连续 3 次密码错误。若忘记密码，可回到豆包选择“重置 MySQL 密码”或改用 SQLite。" -ForegroundColor Red
            Read-Host '按回车退出'; exit 1
        }
    }

    # 1) 建库 + 专用账号 + 授权（密码为随机字母数字，可直接拼 SQL）
    $appPwd = New-RandomPassword
    $sql = @"
CREATE DATABASE IF NOT EXISTS $dbName CHARACTER SET utf8mb4 COLLATE utf8mb4_general_ci;
CREATE USER IF NOT EXISTS '$appUser'@'localhost' IDENTIFIED WITH caching_sha2_password BY '$appPwd';
ALTER USER '$appUser'@'localhost' IDENTIFIED WITH caching_sha2_password BY '$appPwd';
GRANT ALL PRIVILEGES ON $dbName.* TO '$appUser'@'localhost';
FLUSH PRIVILEGES;
"@
    Write-Host "正在创建数据库 $dbName 和专用账号 $appUser ..." -ForegroundColor Cyan
    & $mysql --defaults-extra-file="$rootCnf" -e $sql
    if ($LASTEXITCODE -ne 0) { throw "建库或授权失败（见上方 MySQL 报错）。" }

    # 2) 写应用配置（仅本机；该账号只能访问 xingyunji 库）
    $cfg = [ordered]@{
        host     = '127.0.0.1'
        port     = 3306
        user     = $appUser
        password = $appPwd
        database = $dbName
        charset  = 'utf8mb4'
    }
    $json = $cfg | ConvertTo-Json
    [IO.File]::WriteAllText($cfgPath, $json, (New-Object System.Text.UTF8Encoding($false)))
    try {
        icacls $cfgPath /inheritance:r /grant:r "$($env:USERNAME):(R,W)" "SYSTEM:F" "Administrators:F" | Out-Null
    } catch {}
    Write-Host "[OK] 已写入配置: $cfgPath" -ForegroundColor Green

    # 3) 用专用账号验证并建表
    $appCnf = New-DefaultsFile -User $appUser -Password $appPwd
    try {
        $who = & $mysql --defaults-extra-file="$appCnf" -N -e "SELECT CONCAT(CURRENT_USER(),' -> ',DATABASE());" $dbName 2>&1
        if ($LASTEXITCODE -ne 0) { throw "专用账号验证失败: $who" }
        Write-Host "[OK] 专用账号连接验证: $who" -ForegroundColor Green
    }
    finally {
        Remove-Item $appCnf -Force -ErrorAction SilentlyContinue
    }

    if (Test-Path $pyExe) {
        Write-Host "正在创建数据表 ..." -ForegroundColor Cyan
        $env:PYTHONUTF8 = '1'
        & $pyExe -X utf8 -c "import sys; sys.path.insert(0, sys.argv[1]); import db; db.init_schema(); print('[OK] 数据表就绪')" "$dir"
        if ($LASTEXITCODE -ne 0) { throw "建表失败，请检查上方 Python 报错。" }
    } else {
        Write-Host "[!] 未找到 venv Python，已跳过自动建表（后端首次启动也会自动建表）。" -ForegroundColor Yellow
    }

    Write-Host ""
    Write-Host "============ 数据库初始化完成 ============" -ForegroundColor Green
    Write-Host "库名: $dbName   账号: $appUser"
    Write-Host "配置文件: $cfgPath（请勿外发）"
    Write-Host "回到豆包告诉云云“数据库好了”即可继续。"
    Write-Host ""
    Read-Host '按回车关闭本窗口'
}
catch {
    Write-Host ""
    Write-Host "[X] $($_.Exception.Message)" -ForegroundColor Red
    Read-Host '按回车退出'
    exit 1
}
finally {
    if ($rootCnf) { Remove-Item $rootCnf -Force -ErrorAction SilentlyContinue }
}
