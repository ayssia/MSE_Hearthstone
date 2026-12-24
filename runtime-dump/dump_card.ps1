<#
.SYNOPSIS
  把客户端里当前打开的那张大卡的运行时状态归档到 runtime_dump\cards\<标签>\

.DESCRIPTION
  依次下发 dump / geom / treedump / textdump / shot。
  插件每 0.4 s 轮询 runtime_dump\cmd.txt，读到一条就执行并删掉文件，
  所以必须一条一条写、等文件被删掉再写下一条。
  跑完把本次新产生的文件/目录全部移到 cards\<标签>\ 下。

.EXAMPLE
  pwsh -File D:\tools\trae_projects\MSE_Hearthstone\runtime-dump\dump_card.ps1 -Label 单种族-亡灵
  pwsh -File D:\tools\trae_projects\MSE_Hearthstone\runtime-dump\dump_card.ps1 -Label 双种族-亡灵龙
#>
param(
    [Parameter(Mandatory = $true)][string]$Label,
    [int]$SettleSeconds = 0.5
)

$root    = 'D:\tools\trae_projects\MSE_Hearthstone\runtime_dump'
$cmdPath = Join-Path $root 'cmd.txt'
$dest    = Join-Path $root ('cards\' + $Label)

if (-not (Test-Path -LiteralPath $root)) { throw "找不到 $root" }
New-Item -ItemType Directory -Force -Path $dest | Out-Null

# 残留的 cmd.txt 会让第一条命令错位，先清掉
if (Test-Path -LiteralPath $cmdPath) { Remove-Item -LiteralPath $cmdPath -Force }

$t0 = Get-Date
foreach ($c in 'dump', 'geom', 'treedump', 'textdump', 'shot') {
    Set-Content -LiteralPath $cmdPath -Value $c -Encoding ascii

    $deadline = (Get-Date).AddSeconds(8)
    while (Test-Path -LiteralPath $cmdPath) {
        if ((Get-Date) -gt $deadline) {
            throw "插件没有消费 cmd.txt：客户端没运行，或 BepInEx 没加载 HS Render Dump"
        }
        Start-Sleep -Milliseconds 200
    }
    Start-Sleep -Seconds $SettleSeconds
    Write-Host ("sent " + $c)
}

Get-ChildItem -LiteralPath $root -Force |
    Where-Object { $_.LastWriteTime -gt $t0 } |
    Sort-Object LastWriteTime |
    ForEach-Object {
        Move-Item -LiteralPath $_.FullName -Destination $dest -Force
        Write-Host ("  -> " + $_.Name)
    }

Write-Host ""
Write-Host ("已归档到 " + $dest)
Get-ChildItem -LiteralPath $dest -Force | Select-Object Length, Name | Format-Table -AutoSize
