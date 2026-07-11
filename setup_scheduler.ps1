# AI News Emailer - Windows 计划任务配置脚本
# 以管理员身份运行此脚本以创建每天早上 8:00 的定时任务
#
# 运行方式:
#   PowerShell (管理员):
#     Set-ExecutionPolicy -ExecutionPolicy RemoteSigned -Scope CurrentUser
#     .\setup_scheduler.ps1
#
# 或一键运行:
#   PowerShell (管理员):
#     powershell -ExecutionPolicy Bypass -File setup_scheduler.ps1

param(
    [string]$TaskName = "AI News Daily Emailer",
    [string]$ScriptPath = "",
    [string]$PythonPath = "",
    [int]$Hour = 8,
    [int]$Minute = 0
)

# 获取脚本所在目录
if (-not $ScriptPath) {
    $ScriptPath = Join-Path $PSScriptRoot "ai_news_emailer.py"
}

# 自动查找 Python
if (-not $PythonPath) {
    # 尝试多个可能的 Python 路径
    $candidates = @(
        (Get-Command python -ErrorAction SilentlyContinue | Select-Object -ExpandProperty Source),
        "C:\Users\$env:USERNAME\AppData\Local\Programs\Python\Python312\python.exe",
        "C:\Users\$env:USERNAME\AppData\Local\Programs\Python\Python311\python.exe",
        "C:\Users\$env:USERNAME\AppData\Local\Programs\Python\Python313\python.exe",
        "C:\Program Files\Python312\python.exe",
        "C:\Program Files\Python311\python.exe",
        "C:\Python312\python.exe"
    )
    foreach ($candidate in $candidates) {
        if ($candidate -and (Test-Path $candidate)) {
            $PythonPath = $candidate
            break
        }
    }
}

if (-not $PythonPath -or -not (Test-Path $PythonPath)) {
    Write-Host "错误: 找不到 Python 解释器！" -ForegroundColor Red
    Write-Host "请手动安装 Python 后再运行此脚本。" -ForegroundColor Red
    Write-Host "下载: https://www.python.org/downloads/" -ForegroundColor Yellow
    exit 1
}

if (-not (Test-Path $ScriptPath)) {
    Write-Host "错误: 找不到脚本文件: $ScriptPath" -ForegroundColor Red
    exit 1
}

Write-Host "========================================" -ForegroundColor Cyan
Write-Host "  AI News Emailer - 计划任务配置" -ForegroundColor Cyan
Write-Host "========================================" -ForegroundColor Cyan
Write-Host ""
Write-Host "任务名称: $TaskName" -ForegroundColor White
Write-Host "Python 路径: $PythonPath" -ForegroundColor White
Write-Host "脚本路径: $ScriptPath" -ForegroundColor White
Write-Host "执行时间: 每天 $Hour`:$($Minute.ToString('00'))" -ForegroundColor White
Write-Host ""

# 构建执行命令
$WorkingDir = Split-Path $ScriptPath -Parent
$ActionArgs = "-NoProfile -ExecutionPolicy Bypass -Command `"& '$PythonPath' '$ScriptPath' >> '$WorkingDir\scheduler_run.log' 2>&1`""
$Action = New-ScheduledTaskAction -Execute "powershell.exe" -Argument $ActionArgs -WorkingDirectory $WorkingDir

# 触发器: 每天早上 8:00
$Trigger = New-ScheduledTaskTrigger -Daily -At "$($Hour):$($Minute.ToString('00'))"

# 设置: 最高可用性
$Settings = New-ScheduledTaskSettingsSet `
    -StartWhenAvailable `
    -AllowStartIfOnBatteries `
    -DontStopIfGoingOnBatteries `
    -MultipleInstances IgnoreNew `
    -WakeToRun `
    -ExecutionTimeLimit (New-TimeSpan -Minutes 10)

# 以当前用户身份运行
$Principal = New-ScheduledTaskPrincipal -UserId "$env:USERDOMAIN\$env:USERNAME" -LogonType Interactive -RunLevel Limited

# 删除旧任务（如果存在）
$existing = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
if ($existing) {
    Write-Host "发现已存在的计划任务，正在更新…" -ForegroundColor Yellow
    Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false
}

# 注册新任务
try {
    Register-ScheduledTask `
        -TaskName $TaskName `
        -Action $Action `
        -Trigger $Trigger `
        -Settings $Settings `
        -Principal $Principal `
        -Description "每天早上 $Hour`:$($Minute.ToString('00')) 自动抓取 AI 新闻并发送邮件到指定收件人" `
        -Force | Out-Null

    Write-Host "✅ 计划任务创建成功！" -ForegroundColor Green
    Write-Host ""
    Write-Host "任务将在每天早上 $Hour`:$($Minute.ToString('00')) 自动运行。" -ForegroundColor White
    Write-Host ""
    Write-Host "管理计划任务:" -ForegroundColor Cyan
    Write-Host "  - 查看: taskschd.msc (搜索 '$TaskName')" -ForegroundColor White
    Write-Host "  - 手动运行: Get-ScheduledTask '$TaskName' | Start-ScheduledTask" -ForegroundColor White
    Write-Host "  - 删除: Unregister-ScheduledTask '$TaskName' -Confirm:`$false" -ForegroundColor White
    Write-Host ""
    Write-Host "⚠️  重要提醒:" -ForegroundColor Yellow
    Write-Host "  1. 请先编辑 config.json 填入你的 QQ 邮箱和 SMTP 授权码" -ForegroundColor Yellow
    Write-Host "  2. QQ邮箱SMTP授权码获取: 设置 → 账户 → POP3/SMTP服务 → 开启" -ForegroundColor Yellow
    Write-Host "  3. 运行测试: python ai_news_emailer.py --test" -ForegroundColor Yellow
} catch {
    Write-Host "❌ 创建计划任务失败: $_" -ForegroundColor Red
    Write-Host ""
    Write-Host "请尝试以管理员身份运行此脚本。" -ForegroundColor Yellow
    exit 1
}
