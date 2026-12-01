$ErrorActionPreference = "Continue"
$ip = Read-Host "请输入平板的 IP 地址（例如 192.168.106.254）"
$user = Read-Host "请输入账户名（直接回车 = backstageservice）"
if ([string]::IsNullOrWhiteSpace($user)) { $user = "backstageservice" }
$dir = Join-Path $PSScriptRoot "ssh-logs"; New-Item -ItemType Directory -Force $dir | Out-Null
$out = Join-Path $dir ("ssh-" + (Get-Date -Format "MMdd-HHmmss") + ".txt")
Write-Host "输出会同时保存到 $out"
Write-Host "接下来输入 $user 的密码（输入时不显示）。"
Get-Content (Join-Path $PSScriptRoot "remote.sh") -Raw | ssh -o StrictHostKeyChecking=accept-new -o LogLevel=ERROR -o ServerAliveInterval=5 -o ServerAliveCountMax=3 "$user@$ip" "tr -d '\r' | bash" 2>&1 | ForEach-Object { "$_" } | Tee-Object -FilePath $out
Write-Host "连接结束（平板冻住、密码错误或你按了 Ctrl+C）。日志在 $out"
Read-Host "按回车关闭"
