<#
.SYNOPSIS
  india-equity-intelligence command line. Run with Windows PowerShell 5.1 or pwsh 7+.
.EXAMPLE
  powershell -NoProfile -ExecutionPolicy Bypass -File scripts/iei.ps1 decide
  ... iei.ps1 import -File holdings.csv
  ... iei.ps1 add-txn -Ticker ITC -Type BUY -Quantity 50 -Price 410.25 -Date 2025-03-02
  ... iei.ps1 add-action -Ticker VBL -Type BONUS -Ratio 2.5 -Date 2023-06-08 -Source <NSE filing url>
  ... iei.ps1 add-action -Ticker ITC -Type DEMERGER -NewTicker ITCHOTELS -Ratio 0.1 -CostShare 0.27 -Date 2025-01-06 -Source <url>
  ... iei.ps1 set-thesis -Ticker ITC -File thesis.json
  ... iei.ps1 run -Bundle bundle.json
#>
param(
    [Parameter(Position = 0)][ValidateSet('init', 'decide', 'import', 'add-txn', 'add-action', 'set-thesis', 'revise-thesis', 'show', 'run', 'holiday-notice', 'mark-holiday', 'fetch-prices', 'normalize', 'export-check', 'calendar', 'cron-hint', 'prefill')]
    [string]$Command = 'show',
    [string]$DataDir, [string]$File, [string]$Bundle, [string]$Ticker, [string]$Type, $Quantity, $Price, [string]$Date, [string]$PurchaseDate,
    $Ratio, [string]$Reason, [string]$Source, [string]$NowUtc, [string]$Tickers, [string]$Path, [int]$Year, [string]$NewTicker, $CostShare, [string]$Name
)
$ErrorActionPreference = 'Stop'
Import-Module (Join-Path $PSScriptRoot 'IEI.Core.psm1') -DisableNameChecking -Force
Import-Module (Join-Path $PSScriptRoot 'IEI.Analysis.psm1') -DisableNameChecking -Force
Import-Module (Join-Path $PSScriptRoot 'IEI.Report.psm1') -DisableNameChecking -Force
Import-Module (Join-Path $PSScriptRoot 'IEI.Fetch.psm1') -DisableNameChecking -Force

function Out-Json($o) { ConvertTo-Json -InputObject $o -Depth 30 }
$now = [datetime]::UtcNow
if ($NowUtc) { $now = [datetime]::Parse($NowUtc, [Globalization.CultureInfo]::InvariantCulture, [Globalization.DateTimeStyles]::AdjustToUniversal -bor [Globalization.DateTimeStyles]::AssumeUniversal) }
$dd = Get-IEIDataDir $DataDir

switch ($Command) {
    'init' { $d = Initialize-IEIDataDir $dd; Out-Json @{ dataDir = $d; initialized = $true } }
    'decide' {
        Initialize-IEIDataDir $dd | Out-Null
        Out-Json (Get-IEIRunDecision -NowUtc $now -State (Read-IEIJson (Join-Path $dd 'state.json') @{}) -Config (Get-IEIConfig $dd))
    }
    'calendar' {
        if (-not $Year) { $Year = (Get-Date).Year }
        $cfg = Get-IEIConfig $dd
        $h = Get-IEIHolidays $Year $cfg | Sort-Object { $_.date } | ForEach-Object { @{ date = (Format-IEIDate $_.date); name = $_.name } }
        Out-Json @{ year = $Year; holidays = @($h) }
    }
    'cron-hint' { Out-Json (Get-IEICronHint -LocalZoneId $Path) }
    'normalize' { Out-Json @(($Tickers -split '[,;]+' | ForEach-Object { $_.Trim() } | Where-Object { $_ }) | ForEach-Object { ConvertTo-IEITicker $_ }) }
    'import' { Initialize-IEIDataDir $dd | Out-Null; Out-Json (Import-IEIHoldings -Path $File -DataDir $dd -AsOf $Date -Source $Source) }
    'add-txn' {
        Initialize-IEIDataDir $dd | Out-Null
        $n = ConvertTo-IEITicker $Ticker
        if (-not $n.valid) { throw "Invalid ticker: $Ticker. $($n.notes -join ' ')" }
        $reg = Get-IEIRegister $dd
        Add-IEISecurity -Register $reg -Ticker $n.ticker -RenamedFrom $n.renamedFrom -ShareClass $n.shareClass | Out-Null
        if (-not $Source) { $Source = 'recipient-supplied (chat)' }
        $t = Add-IEITransaction -Register $reg -Ticker $n.ticker -Type $Type -Date $Date -Quantity $Quantity -Price $Price -PurchaseDate $PurchaseDate -Ratio $Ratio -Source $Source
        Save-IEIRegister $reg $dd
        Out-Json @{ added = $t; notes = $n.notes }
    }
    'add-action' {
        # Verified corporate action: SPLIT | BONUS | DIVIDEND | DEMERGER | RENAME (merger with -Ratio)
        $reg = Get-IEIRegister $dd
        if (-not $Source) { throw 'add-action requires -Source (link to the NSE/BSE corporate-action filing or company announcement).' }
        if ($Type -notin @('SPLIT', 'BONUS', 'DIVIDEND', 'DEMERGER', 'RENAME')) { throw 'add-action -Type must be SPLIT, BONUS, DIVIDEND, DEMERGER or RENAME.' }
        $tk = $Ticker.ToUpper()
        $amt = $(if ($Type -eq 'DIVIDEND') { $Price } else { $null })
        $t = Add-IEITransaction -Register $reg -Ticker $tk -Type $Type -Date $Date -Ratio $Ratio -AmountPerShare $amt -NewTicker $(if ($NewTicker) { $NewTicker.ToUpper() } else { $null }) -CostShare $CostShare -Source $Source -Verified $true
        if ($NewTicker -and -not $reg.securities.Contains($NewTicker.ToUpper())) { Add-IEISecurity -Register $reg -Ticker $NewTicker.ToUpper() -Name $Name -RenamedFrom $(if ($Type -eq 'RENAME') { $tk } else { $null }) | Out-Null }
        Save-IEIRegister $reg $dd
        Out-Json @{ added = $t; note = $(if ($null -eq $t) { 'Already recorded (idempotent).' } else { 'Recorded.' }) }
    }
    'mark-holiday' {
        # Records an unscheduled/unknown NSE closure for -Date (e.g. detected because the Nifty did not trade) and issues the notice.
        $cfgPath = Join-Path $dd 'config.json'
        $cfg = Read-IEIJson $cfgPath (Get-IEIDefaultConfig)
        $d = ConvertTo-IEIDate $Date
        if (-not $d) { throw 'mark-holiday requires -Date yyyy-MM-dd.' }
        if (-not $cfg.Contains('nseHolidays')) { $cfg.nseHolidays = [ordered]@{} }
        $y = "$($d.Year)"
        if (-not $cfg.nseHolidays.Contains($y)) { $cfg.nseHolidays[$y] = @() }
        $cfg.nseHolidays[$y] = @($cfg.nseHolidays[$y]) + @{ date = (Format-IEIDate $d); name = $(if ($Reason) { $Reason } else { 'NSE closed (detected: no index bar)' }) }
        Write-IEIJson $cfgPath $cfg
        $st = Read-IEIJson (Join-Path $dd 'state.json') ([ordered]@{}); $st.lastHolidayNotice = (Format-IEIDate $d); Write-IEIJson (Join-Path $dd 'state.json') $st
        Out-Json @{ recorded = (Format-IEIDate $d); note = 'Added to nseHolidays in config.json. Add the full published NSE list for the year when available.' }
    }
    'set-thesis' {
        $ts = Get-IEIThesisStore $dd
        $e = Set-IEIOriginalThesis -Store $ts -Ticker $Ticker.ToUpper() -Thesis (Read-IEIJson $File $null)
        Save-IEIThesisStore $ts $dd
        Out-Json @{ ticker = $Ticker.ToUpper(); recordedAt = $e.original.recordedAt; integrity = $e.original.integrity }
    }
    'revise-thesis' {
        if (-not $Reason) { throw 'revise-thesis requires -Reason.' }
        $ts = Get-IEIThesisStore $dd
        $e = Add-IEIThesisRevision -Store $ts -Ticker $Ticker.ToUpper() -Changes (Read-IEIJson $File $null) -Reason $Reason -SourceDate $Date
        Save-IEIThesisStore $ts $dd
        Out-Json @{ ticker = $Ticker.ToUpper(); revisions = @($e.revisions).Count }
    }
    'show' {
        Initialize-IEIDataDir $dd | Out-Null
        $reg = Get-IEIRegister $dd; $ts = Get-IEIThesisStore $dd
        $pos = Get-IEIPositions $reg
        $out = @()
        foreach ($k in $pos.Keys) {
            $p = $pos[$k]; $e = Get-IEIProp $ts.theses $k
            $out += [ordered]@{ ticker = $k; name = (Get-IEIProp (Get-IEIProp $reg.securities $k) 'name'); quantity = $p.quantity; avgCost = $p.avgCost; purchaseDate = $p.purchaseDate; missing = $p.missingFields
                thesis = $(if ($e -and $e.original) { 'original on file' } elseif ($e -and $e.draftFramework) { 'DRAFT framework only' } else { 'none' }); revisions = $(if ($e) { @($e.revisions).Count } else { 0 }) }
        }
        Out-Json @{ dataDir = $dd; holdings = $out }
    }
    'run' {
        if (-not $Bundle) { throw 'run requires -Bundle <research bundle json>.' }
        $dec = Get-IEIRunDecision -NowUtc $now -State (Read-IEIJson (Join-Path $dd 'state.json') @{}) -Config (Get-IEIConfig $dd)
        $r = Invoke-IEIDailyRun -DataDir $dd -BundlePath $Bundle -Decision $dec -NowUtc $now
        Out-Json @{ reportPath = $r.reportPath; alerts = $r.alerts; statuses = $r.statuses }
    }
    'holiday-notice' {
        $st = Read-IEIJson (Join-Path $dd 'state.json') ([ordered]@{})
        $dec = Get-IEIRunDecision -NowUtc $now -State $st -Config (Get-IEIConfig $dd)
        if ($dec.action -ne 'holiday-notice') { Out-Json @{ skipped = $true; decision = $dec }; break }
        $md = New-IEIHolidayNotice -DataDir $dd -Decision $dec
        $p = Join-Path $dd "reports\$($dec.sessionDate)-holiday.md"
        [IO.File]::WriteAllText($p, $md, (New-Object Text.UTF8Encoding $false))
        $st.lastHolidayNotice = $dec.sessionDate
        Write-IEIJson (Join-Path $dd 'state.json') $st
        Out-Json @{ reportPath = $p; markdown = $md }
    }
    'fetch-prices' { $cfg = Get-IEIConfig $dd; Out-Json @(($Tickers -split '[,;\s]+' | Where-Object { $_ }) | ForEach-Object { Get-IEIMarketData $_ '3mo' $cfg }) }
    'prefill' {
        $dec = Get-IEIRunDecision -NowUtc $now -State (Read-IEIJson (Join-Path $dd 'state.json') @{}) -Config (Get-IEIConfig $dd)
        $sd = $(if ($Date) { $Date } elseif ($dec.sessionDate) { $dec.sessionDate } else { Format-IEIDate (Get-IEIPreviousTradingDay ((ConvertTo-IEIMarketTime $now).Date.AddDays(1)) (Get-IEIConfig $dd)) })
        $b = New-IEIBundleSkeleton -DataDir $dd -SessionDate $sd
        if (-not $Bundle) { $Bundle = Join-Path $dd "bundles\work-$sd.json" }
        Write-IEIJson $Bundle $b
        Out-Json @{ bundle = $Bundle; sessionDate = $sd; prices = @($b.prices.Keys); benchmarks = @($b.benchmarks.Keys); candidates = $b.corporateActionCandidates; dataGaps = $b.dataGaps }
    }
    'export-check' {
        # Fails if a package directory contains portfolio data files or credential-like strings.
        if (-not $Path) { $Path = Split-Path -Parent $PSScriptRoot }
        $bad = @()
        foreach ($f in Get-ChildItem -LiteralPath $Path -Recurse -File) {
            if ($f.Name -in @('portfolio.json', 'thesis.json', 'state.json', 'earnings.json', 'evaluations.jsonl', 'alerts.jsonl')) { $bad += "data file: $($f.FullName)" }
            if ($f.Extension -in @('.ps1', '.psm1', '.md', '.json', '.csv', '.txt')) {
                $t = [IO.File]::ReadAllText($f.FullName)
                if ($t -match '(?i)(api[_-]?key|secret|password|token)\s*[:=]\s*["'']?[A-Za-z0-9_\-]{12,}') { $bad += "credential-like string: $($f.FullName)" }
            }
        }
        Out-Json @{ path = $Path; clean = ($bad.Count -eq 0); problems = $bad }
    }
}
