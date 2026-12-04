<#
.SYNOPSIS
  us-equity-intelligence command line. Run with Windows PowerShell 5.1 or pwsh 7+.
.EXAMPLE
  powershell -NoProfile -ExecutionPolicy Bypass -File scripts/uei.ps1 decide
  ... uei.ps1 import -File holdings.csv
  ... uei.ps1 add-txn -Ticker NVDA -Type BUY -Quantity 5 -Price 120.50 -Date 2026-03-02
  ... uei.ps1 set-thesis -Ticker NVDA -File thesis.json
  ... uei.ps1 run -Bundle bundle.json
#>
param(
    [Parameter(Position = 0)][ValidateSet('init', 'decide', 'import', 'add-txn', 'add-split', 'set-thesis', 'revise-thesis', 'show', 'run', 'holiday-notice', 'fetch-prices', 'sec-sync', 'verify-identity', 'normalize', 'export-check', 'calendar', 'cron-hint', 'prefill', 'lint')]
    [string]$Command = 'show',
    [string]$DataDir, [string]$File, [string]$Bundle, [string]$Ticker, [string]$Type, $Quantity, $Price, [string]$Date, [string]$PurchaseDate,
    $Ratio, [string]$Reason, [string]$Source, [string]$NowUtc, [string]$Tickers, [string]$Path, [int]$Year
)
$ErrorActionPreference = 'Stop'
Import-Module (Join-Path $PSScriptRoot 'UEI.Core.psm1') -DisableNameChecking -Force
Import-Module (Join-Path $PSScriptRoot 'UEI.Analysis.psm1') -DisableNameChecking -Force
Import-Module (Join-Path $PSScriptRoot 'UEI.Report.psm1') -DisableNameChecking -Force
Import-Module (Join-Path $PSScriptRoot 'UEI.Fetch.psm1') -DisableNameChecking -Force

function Out-Json($o) { ConvertTo-Json -InputObject $o -Depth 30 }
$now = [datetime]::UtcNow
if ($NowUtc) { $now = [datetime]::Parse($NowUtc, [Globalization.CultureInfo]::InvariantCulture, [Globalization.DateTimeStyles]::AdjustToUniversal -bor [Globalization.DateTimeStyles]::AssumeUniversal) }
$dd = Get-UEIDataDir $DataDir

switch ($Command) {
    'init' { $d = Initialize-UEIDataDir $dd; Out-Json @{ dataDir = $d; initialized = $true } }
    'decide' {
        Initialize-UEIDataDir $dd | Out-Null
        Out-Json (Get-UEIRunDecision -NowUtc $now -State (Read-UEIJson (Join-Path $dd 'state.json') @{}) -Config (Get-UEIConfig $dd))
    }
    'calendar' {
        if (-not $Year) { $Year = (Get-Date).Year }
        $cfg = Get-UEIConfig $dd
        $h = Get-UEIHolidays $Year $cfg | Sort-Object { $_.date } | ForEach-Object { @{ date = (Format-UEIDate $_.date); name = $_.name } }
        Out-Json @{ year = $Year; holidays = @($h) }
    }
    'cron-hint' { Out-Json (Get-UEICronHint -LocalZoneId $Path) }
    'normalize' { Out-Json @(($Tickers -split '[,;\s]+' | Where-Object { $_ }) | ForEach-Object { ConvertTo-UEITicker $_ }) }
    'import' { Initialize-UEIDataDir $dd | Out-Null; Out-Json (Import-UEIHoldings -Path $File -DataDir $dd -AsOf $Date -Source $Source) }
    'add-txn' {
        Initialize-UEIDataDir $dd | Out-Null
        $n = ConvertTo-UEITicker $Ticker
        if (-not $n.valid) { throw "Invalid ticker: $Ticker. $($n.notes -join ' ')" }
        $reg = Get-UEIRegister $dd
        Add-UEISecurity -Register $reg -Ticker $n.ticker -RenamedFrom $n.renamedFrom -ShareClass $n.shareClass | Out-Null
        if (-not $Source) { $Source = 'recipient-supplied (chat)' }
        $t = Add-UEITransaction -Register $reg -Ticker $n.ticker -Type $Type -Date $Date -Quantity $Quantity -Price $Price -PurchaseDate $PurchaseDate -Ratio $Ratio -Source $Source
        Save-UEIRegister $reg $dd
        Out-Json @{ added = $t; notes = $n.notes }
    }
    'add-split' {
        $reg = Get-UEIRegister $dd
        if (-not $Source) { throw 'add-split requires -Source (link to the company announcement or exchange notice).' }
        $t = Add-UEITransaction -Register $reg -Ticker $Ticker.ToUpper() -Type SPLIT -Date $Date -Ratio $Ratio -Source $Source -Verified $true
        Save-UEIRegister $reg $dd
        Out-Json @{ added = $t; note = $(if ($null -eq $t) { 'Split already recorded (idempotent).' } else { 'Recorded.' }) }
    }
    'set-thesis' {
        $ts = Get-UEIThesisStore $dd
        $e = Set-UEIOriginalThesis -Store $ts -Ticker $Ticker.ToUpper() -Thesis (Read-UEIJson $File $null)
        Save-UEIThesisStore $ts $dd
        Out-Json @{ ticker = $Ticker.ToUpper(); recordedAt = $e.original.recordedAt; integrity = $e.original.integrity }
    }
    'revise-thesis' {
        if (-not $Reason) { throw 'revise-thesis requires -Reason.' }
        $ts = Get-UEIThesisStore $dd
        $e = Add-UEIThesisRevision -Store $ts -Ticker $Ticker.ToUpper() -Changes (Read-UEIJson $File $null) -Reason $Reason -SourceDate $Date
        Save-UEIThesisStore $ts $dd
        Out-Json @{ ticker = $Ticker.ToUpper(); revisions = @($e.revisions).Count }
    }
    'show' {
        Initialize-UEIDataDir $dd | Out-Null
        $reg = Get-UEIRegister $dd; $ts = Get-UEIThesisStore $dd
        $pos = Get-UEIPositions $reg
        $out = @()
        foreach ($k in $pos.Keys) {
            $p = $pos[$k]; $e = Get-UEIProp $ts.theses $k
            $out += [ordered]@{ ticker = $k; name = (Get-UEIProp (Get-UEIProp $reg.securities $k) 'name'); quantity = $p.quantity; avgCost = $p.avgCost; purchaseDate = $p.purchaseDate; missing = $p.missingFields
                thesis = $(if ($e -and $e.original) { 'original on file' } elseif ($e -and $e.draftFramework) { 'DRAFT framework only' } else { 'none' }); revisions = $(if ($e) { @($e.revisions).Count } else { 0 }) }
        }
        Out-Json @{ dataDir = $dd; holdings = $out }
    }
    'run' {
        if (-not $Bundle) { throw 'run requires -Bundle <research bundle json>.' }
        $dec = Get-UEIRunDecision -NowUtc $now -State (Read-UEIJson (Join-Path $dd 'state.json') @{}) -Config (Get-UEIConfig $dd)
        $r = Invoke-UEIDailyRun -DataDir $dd -BundlePath $Bundle -Decision $dec -NowUtc $now
        $style = @(Test-UEIWritingStyle (Read-UEIJson $Bundle @{}))
        Out-Json @{ reportPath = $r.reportPath; alerts = $r.alerts; statuses = $r.statuses; styleProblems = $style.Count }
    }
    'lint' {
        # Street Read writing standard check on the research bundle (run before 'run'; fix and re-run until clean)
        if (-not $Bundle) { throw 'lint requires -Bundle <research bundle json>.' }
        $p = @(Test-UEIWritingStyle (Read-UEIJson $Bundle @{}))
        Out-Json ([ordered]@{ ok = ($p.Count -eq 0); count = $p.Count; problems = $p })
    }
    'holiday-notice' {
        $st = Read-UEIJson (Join-Path $dd 'state.json') ([ordered]@{})
        $dec = Get-UEIRunDecision -NowUtc $now -State $st -Config (Get-UEIConfig $dd)
        if ($dec.action -ne 'holiday-notice') { Out-Json @{ skipped = $true; decision = $dec }; break }
        $md = New-UEIHolidayNotice -DataDir $dd -Decision $dec
        $p = Join-Path $dd "reports\$($dec.sessionDate)-holiday.md"
        [IO.File]::WriteAllText($p, $md, (New-Object Text.UTF8Encoding $false))
        $st.lastHolidayNotice = $dec.sessionDate
        Write-UEIJson (Join-Path $dd 'state.json') $st
        Out-Json @{ reportPath = $p; markdown = $md }
    }
    'fetch-prices' { $cfg = Get-UEIConfig $dd; Out-Json @(($Tickers -split '[,;\s]+' | Where-Object { $_ }) | ForEach-Object { Get-UEIMarketData $_ '3mo' $cfg }) }
    'prefill' {
        $dec = Get-UEIRunDecision -NowUtc $now -State (Read-UEIJson (Join-Path $dd 'state.json') @{}) -Config (Get-UEIConfig $dd)
        $sd = $(if ($Date) { $Date } elseif ($dec.sessionDate) { $dec.sessionDate } else { Format-UEIDate (Get-UEIPreviousTradingDay ((ConvertTo-UEIEastern $now).Date.AddDays(1)) (Get-UEIConfig $dd)) })
        $b = New-UEIBundleSkeleton -DataDir $dd -SessionDate $sd
        if (-not $Bundle) { $Bundle = Join-Path $dd "bundles\work-$sd.json" }
        Write-UEIJson $Bundle $b
        Out-Json @{ bundle = $Bundle; sessionDate = $sd; prices = @($b.prices.Keys); benchmarks = @($b.benchmarks.Keys); candidates = $b.corporateActionCandidates; dataGaps = $b.dataGaps }
    }
    'sec-sync' { Out-Json @{ cache = (Update-UEISecCache $dd) } }
    'verify-identity' {
        $reg = Get-UEIRegister $dd
        $out = @()
        foreach ($k in @($reg.securities.Keys)) {
            $r = Resolve-UEIIdentity $k $dd
            if ($r.verified) { $s = $reg.securities[$k]; $s.identityVerified = $true; $s.cik = $r.cik; $s.exchange = $r.exchange; if (-not $s.name) { $s.name = $r.name }; if ($r.currency) { $s.currency = $r.currency } }
            $out += $r
        }
        Save-UEIRegister $reg $dd
        Out-Json $out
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
