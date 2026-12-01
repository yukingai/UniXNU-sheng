$key = Join-Path $env:USERPROFILE ".ssh\id_ed25519"
if (-not (Test-Path $key)) {
  New-Item -ItemType Directory -Force (Split-Path $key) | Out-Null
  ssh-keygen -t ed25519 -N '""' -C "sheng-ssh" -f $key
}
$pub = Get-Content "$key.pub" -Raw
Set-Clipboard -Value $pub.Trim()
Write-Host ""
Write-Host "你的 SSH 公钥（已经复制到剪贴板）："
Write-Host $pub
Write-Host "接下来浏览器会打开 GitHub 的“添加 SSH 密钥”页面："
Write-Host "  Title 随便填，比如 sheng；Key 里按 Ctrl+V 粘贴；然后点 Add SSH key。"
Start-Process "https://github.com/settings/ssh/new"
Read-Host "添加好以后按回车关闭"
