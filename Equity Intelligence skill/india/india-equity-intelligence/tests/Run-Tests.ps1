<#
  Self-contained test suite for india-equity-intelligence (no Pester needed). All data is SYNTHETIC.
  Run:  powershell -NoProfile -ExecutionPolicy Bypass -File tests/Run-Tests.ps1
#>
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
Import-Module (Join-Path $root 'scripts/IEI.Core.psm1') -DisableNameChecking -Force
Import-Module (Join-Path $root 'scripts/IEI.Analysis.psm1') -DisableNameChecking -Force
Import-Module (Join-Path $root 'scripts/IEI.Report.psm1') -DisableNameChecking -Force

$script:pass = 0; $script:fail = @(); $script:group = ''
function Group($n) { $script:group = $n; Write-Host "`n== $n" -ForegroundColor Cyan }
function Check([string]$name, [bool]$cond, $detail = '') {
    if ($cond) { $script:pass++; Write-Host "  ok   $name" }
    else { $script:fail += "[$script:group] $name $detail"; Write-Host "  FAIL $name $detail" -ForegroundColor Red }
}
function Near($a, $b, $tol = 0.01) { return ($null -ne $a -and [math]::Abs([double]$a - [double]$b) -le $tol) }
function Utc([string]$s) { return [datetime]::Parse($s, [Globalization.CultureInfo]::InvariantCulture, [Globalization.DateTimeStyles]::AdjustToUniversal -bor [Globalization.DateTimeStyles]::AssumeUniversal) }

$cfg = Get-IEIDefaultConfig
$tmp = Join-Path ([IO.Path]::GetTempPath()) ("iei-test-" + [guid]::NewGuid().ToString('N').Substring(0, 8))
$fx = Join-Path $PSScriptRoot 'fixtures'
$Rs = [string][char]0x20B9

try {
    Group 'NSE calendar'
    Check '2026 list has 16 weekday closures' (@(Get-IEIHolidays 2026 $cfg).Count -eq 16)
    Check 'Guru Nanak Jayanti 2026-11-24 closed' (-not (Test-IEITradingDay ([datetime]'2026-11-24') $cfg))
    Check 'Diwali Balipratipada 2026-11-10 closed' (-not (Test-IEITradingDay ([datetime]'2026-11-10') $cfg))
    Check 'Ordinary Wednesday 2026-11-18 open' (Test-IEITradingDay ([datetime]'2026-11-18') $cfg)
    Check 'Muhurat Sunday 2026-11-08 counts as a session' (Test-IEITradingDay ([datetime]'2026-11-08') $cfg)
    Check 'Ordinary Saturday closed' (-not (Test-IEITradingDay ([datetime]'2026-11-21') $cfg))
    Check '2027 list not yet on file -> flagged unknown' (-not (Test-IEIHolidayListKnown 2027 $cfg))

    Group 'Scenario: trading day / weekend / holiday / special session (gate)'
    $d = Get-IEIRunDecision -NowUtc (Utc '2026-11-18T13:05:00Z') -State @{ lastReportSession = '2026-11-17' } -Config $cfg
    Check 'Wed 18:35 IST -> full report for 2026-11-18' ($d.action -eq 'full-report' -and $d.sessionDate -eq '2026-11-18' -and -not $d.catchUp) ($d | ConvertTo-Json -Compress)
    $d = Get-IEIRunDecision -NowUtc (Utc '2026-11-18T13:05:00Z') -State @{ lastReportSession = '2026-11-18' } -Config $cfg
    Check 'Duplicate firing -> skip' ($d.action -eq 'skip')
    $d = Get-IEIRunDecision -NowUtc (Utc '2026-11-18T12:00:00Z') -State @{ lastReportSession = '2026-11-17' } -Config $cfg
    Check '17:30 IST -> not due yet' ($d.action -eq 'skip' -and $d.reason -like '*not due*') $d.reason
    $d = Get-IEIRunDecision -NowUtc (Utc '2026-11-21T13:05:00Z') -State @{ lastReportSession = '2026-11-20' } -Config $cfg
    Check 'Saturday -> skip (weekend)' ($d.action -eq 'skip' -and $d.reason -like 'Weekend*')
    $d = Get-IEIRunDecision -NowUtc (Utc '2026-11-24T13:05:00Z') -State @{ lastReportSession = '2026-11-23' } -Config $cfg
    Check 'Guru Nanak Jayanti -> holiday notice' ($d.action -eq 'holiday-notice' -and $d.holiday -like 'Prakash Gurpurb*') ($d | ConvertTo-Json -Compress)
    $d = Get-IEIRunDecision -NowUtc (Utc '2026-11-24T13:05:00Z') -State @{ lastReportSession = '2026-11-23'; lastHolidayNotice = '2026-11-24' } -Config $cfg
    Check 'Holiday notice not repeated' ($d.action -eq 'skip')
    $d = Get-IEIRunDecision -NowUtc (Utc '2026-11-16T12:00:00Z') -State @{ lastReportSession = '2026-11-12' } -Config $cfg
    Check 'Missed Friday -> catch-up report' ($d.action -eq 'full-report' -and $d.catchUp -and $d.sessionDate -eq '2026-11-13')
    $d = Get-IEIRunDecision -NowUtc (Utc '2026-11-08T13:05:00Z') -State @{ lastReportSession = '2026-11-06' } -Config $cfg
    Check 'Muhurat day 18:35 IST -> waits for evening session' ($d.action -eq 'skip' -and $d.reason -like '*not due*') $d.reason
    $d = Get-IEIRunDecision -NowUtc (Utc '2026-11-08T15:05:00Z') -State @{ lastReportSession = '2026-11-06' } -Config $cfg
    Check 'Muhurat day 20:35 IST -> special-session report' ($d.action -eq 'full-report' -and $d.earlyClose -like 'special session: Muhurat*')
    $d = Get-IEIRunDecision -NowUtc (Utc '2027-01-05T13:05:00Z') -State @{ lastReportSession = '2027-01-04' } -Config $cfg
    Check 'Year without holiday list -> report with warning' ($d.action -eq 'full-report' -and -not $d.holidayListKnown -and $d.warning -like '*mark-holiday*')
    $ny = $(try { [TimeZoneInfo]::FindSystemTimeZoneById('Eastern Standard Time').Id } catch { 'America/New_York' })
    $in = $(try { [TimeZoneInfo]::FindSystemTimeZoneById('India Standard Time').Id } catch { 'Asia/Kolkata' })
    Check 'Cron hint on IST machine -> 30 18 * * 1-5' (((Get-IEICronHint -LocalZoneId $in).cron -join ';') -eq '30 18 * * 1-5')
    Check 'Cron hint on New York machine -> 0 8,9 * * 1-5 (08:00 EST / 09:00 EDT)' (((Get-IEICronHint -LocalZoneId $ny).cron -join ';') -eq '0 8,9 * * 1-5') ((Get-IEICronHint -LocalZoneId $ny).cron -join ';')

    Group 'Scenario: symbols, company names, renamed/merged ticker'
    $t = ConvertTo-IEITicker 'itc'; Check 'itc -> ITC' ($t.ticker -eq 'ITC' -and $t.valid)
    $t = ConvertTo-IEITicker 'Varun Beverages'; Check 'Varun Beverages -> VBL' ($t.ticker -eq 'VBL')
    $t = ConvertTo-IEITicker 'hdfc'; Check 'hdfc -> HDFCBANK with ambiguity + merger note' ($t.ticker -eq 'HDFCBANK' -and ($t.notes -join ' ') -like '*ambiguous*42 HDFC Bank shares per 25*')
    $t = ConvertTo-IEITicker 'icici'; Check 'icici -> ICICIBANK with ambiguity note' ($t.ticker -eq 'ICICIBANK' -and ($t.notes -join ' ') -like '*ICICI Lombard*')
    $t = ConvertTo-IEITicker 'power grid corp'; Check 'power grid corp -> POWERGRID' ($t.ticker -eq 'POWERGRID')
    $t = ConvertTo-IEITicker 'mahindra'; Check 'mahindra -> M&M with Tech Mahindra caveat' ($t.ticker -eq 'M&M' -and ($t.notes -join ' ') -like '*Tech Mahindra*')
    Check 'NSE:m&m -> M&M' ((ConvertTo-IEITicker 'NSE:m&m').ticker -eq 'M&M')
    Check 'BAJAJ-AUTO.NS -> BAJAJ-AUTO' ((ConvertTo-IEITicker 'BAJAJ-AUTO.NS').ticker -eq 'BAJAJ-AUTO')
    $t = ConvertTo-IEITicker 'RELIANCE.BO'; Check 'RELIANCE.BO -> RELIANCE on BSE' ($t.ticker -eq 'RELIANCE' -and $t.exchangeHint -eq 'BSE')
    $t = ConvertTo-IEITicker '500325'; Check 'BSE scrip code accepted' ($t.valid -and $t.exchangeHint -eq 'BSE')
    $t = ConvertTo-IEITicker 'HDFC'; Check 'Upper-case HDFC symbol resolves to HDFCBANK' ($t.ticker -eq 'HDFCBANK')
    Check 'Garbage rejected' (-not (ConvertTo-IEITicker 'not a real company!!').valid)
    $reg = [ordered]@{ securities = [ordered]@{}; transactions = @() }
    Add-IEITransaction -Register $reg -Ticker 'HDFC' -Type SNAPSHOT -Date '2023-01-02' -Quantity 25 -Price 2500 | Out-Null
    Add-IEITransaction -Register $reg -Ticker 'HDFC' -Type RENAME -Date '2023-07-13' -NewTicker 'HDFCBANK' -Ratio 1.68 -Source 'x' | Out-Null
    $p = (Get-IEIPositions $reg)['HDFCBANK']
    Check 'Share-swap merger 25 HDFC -> 42 HDFCBANK, cost carried (62,500)' ((Near $p.quantity 42) -and (Near $p.costBasis 62500) -and (Near $p.avgCost 1488.095 0.01))

    Group 'Scenario: bonus issue and demerger'
    $reg = [ordered]@{ securities = [ordered]@{}; transactions = @() }
    Add-IEITransaction -Register $reg -Ticker 'TESTBANK' -Type SNAPSHOT -Date '2026-01-02' -Quantity 50 -Price 1500 | Out-Null
    Add-IEITransaction -Register $reg -Ticker 'TESTBANK' -Type BONUS -Date '2026-05-15' -Ratio 2 -Source 'x' -Verified $true | Out-Null
    $dup = Add-IEITransaction -Register $reg -Ticker 'TESTBANK' -Type BONUS -Date '2026-05-15' -Ratio 2 -Source 'x' -Verified $true
    $p = (Get-IEIPositions $reg)['TESTBANK']
    Check '1:1 bonus: 50 @ 1500 -> 100 @ 750, cost unchanged' ((Near $p.quantity 100) -and (Near $p.avgCost 750) -and (Near $p.costBasis 75000))
    Check 'Bonus idempotent' ($null -eq $dup)
    $reg = [ordered]@{ securities = [ordered]@{}; transactions = @() }
    Add-IEITransaction -Register $reg -Ticker 'TESTFMCG' -Type SNAPSHOT -Date '2026-01-02' -Quantity 100 -Price 400 | Out-Null
    Add-IEITransaction -Register $reg -Ticker 'TESTFMCG' -Type DEMERGER -Date '2026-03-10' -NewTicker 'TESTHOTEL' -Ratio 0.1 -CostShare 0.25 -Source 'x' -Verified $true | Out-Null
    $ps = Get-IEIPositions $reg
    Check 'Demerger: parent keeps 100 @ 300, child 10 @ 1000, total cost 40,000' ((Near $ps['TESTFMCG'].avgCost 300) -and (Near $ps['TESTHOTEL'].quantity 10) -and (Near $ps['TESTHOTEL'].avgCost 1000) -and (Near ($ps['TESTFMCG'].costBasis + $ps['TESTHOTEL'].costBasis) 40000))
    $reg = [ordered]@{ securities = [ordered]@{}; transactions = @() }
    Add-IEITransaction -Register $reg -Ticker 'TESTFMCG' -Type SNAPSHOT -Date '2026-01-02' -Quantity 100 -Price 400 | Out-Null
    Add-IEITransaction -Register $reg -Ticker 'TESTFMCG' -Type DEMERGER -Date '2026-03-10' -NewTicker 'TESTHOTEL' -Ratio 0.1 -Source 'x' -Verified $true | Out-Null
    $ps = Get-IEIPositions $reg
    Check 'Demerger without cost split: child cost unavailable, parent unchanged' ($null -eq $ps['TESTHOTEL'].avgCost -and (Near $ps['TESTFMCG'].avgCost 400) -and (@($ps['TESTHOTEL'].notes) -join ' ') -like '*not supplied*')

    Group 'Formatting (INR, Indian grouping, crore)'
    Check 'Rs 12,34,567.80 grouping' ((Format-IEIMoney 1234567.8) -eq "${Rs}12,34,567.80") (Format-IEIMoney 1234567.8)
    Check 'Crore formatting' ((Format-IEICrore 12500000000) -eq "${Rs}1,250 cr") (Format-IEICrore 12500000000)

    Group 'Scenario: incomplete thesis / no thesis'
    $inc = [ordered]@{ original = [ordered]@{ statement = 'SYNTHETIC'; recordedAt = '2026-01-01T00:00:00Z'; forecasts = @(); invalidationCriteria = @() }; revisions = @() }
    $inc.original.integrity = 'skip'
    $c = Get-IEIThesisScorecard 'TESTFMCG' $inc @{} @{} $cfg
    Check 'Statement without forecasts -> INSUFFICIENT DATA' ($c.status -eq 'INSUFFICIENT DATA')
    $df = New-IEIDraftFramework 'TESTBANK' 'SYNTHETIC' 'Banking'
    Check 'Banking draft framework uses NIM / NPA / CASA metrics' ((@($df.keyMetrics) -join ' ') -like '*NIM*NPA*' -and $df.label -like 'DRAFT*NOT*')

    Group 'Onboarding'
    $dd = Join-Path $tmp 'data'
    Initialize-IEIDataDir $dd | Out-Null
    $sum = Import-IEIHoldings -Path (Join-Path $fx 'synthetic-holdings.csv') -DataDir $dd -AsOf '2026-01-02'
    Check 'CSV imported 4 holdings (NSE: prefix and .NS suffix handled)' (@($sum.imported).Count -eq 4 -and ($sum.imported -contains 'TESTFMCG') -and ($sum.imported -contains 'TESTBANK'))
    Check 'Broker LTP and P&L columns ignored' (($sum.warnings -join ' ') -like '*Ignored broker-display columns (LTP, P&L)*') ($sum.warnings -join ' ')
    $pos = Get-IEIPositions (Get-IEIRegister $dd)
    Check 'Ticker-only row stored with nothing invented' ($null -eq $pos['TESTAUTO'].quantity -and $null -eq $pos['TESTAUTO'].avgCost)
    Check 'Indian number format "1,500.00" parsed' (Near $pos['TESTBANK'].avgCost 1500)

    Group 'Scenario: ordinary trading day + earnings day + bonus + demerger + missing/stale data (full pipeline)'
    $ts = Get-IEIThesisStore $dd
    Set-IEIOriginalThesis -Store $ts -Ticker 'TESTBANK' -Thesis ([ordered]@{ statement = 'SYNTHETIC: deposit franchise supports 16% loan growth with stable margins'; sourceDate = '2024-11-11'
            forecasts = @([ordered]@{ metric = 'advances_growth_yoy'; period = 'Q2 FY27'; value = 16; unit = 'pct' }, [ordered]@{ metric = 'nim'; period = 'Q2 FY27'; value = 3.6; unit = 'pct' },
                [ordered]@{ metric = 'gnpa_ratio'; period = 'Q2 FY27'; value = 1.5; unit = 'pct'; higherIsBetter = $false }) }) | Out-Null
    Set-IEIOriginalThesis -Store $ts -Ticker 'TESTFMCG' -Thesis ([ordered]@{ statement = 'SYNTHETIC: rural recovery lifts volumes'; sourceDate = '2025-02-03' }) | Out-Null
    Save-IEIThesisStore $ts $dd
    $bp = Join-Path $fx 'synthetic-bundle-2026-11-18.json'
    $now = Utc '2026-11-18T13:05:00Z'
    $dec = Get-IEIRunDecision -NowUtc $now -State (Read-IEIJson (Join-Path $dd 'state.json') @{}) -Config $cfg
    $r = Invoke-IEIDailyRun -DataDir $dd -BundlePath $bp -Decision $dec -NowUtc $now
    $md = $r.markdown
    Check 'Title format' ($md.StartsWith("# INDIA PORTFOLIO DAILY INTELLIGENCE $([char]0x2014) 2026-11-18"))
    $secs = @('A. PORTFOLIO SNAPSHOT', 'B. FIVE MOST IMPORTANT DEVELOPMENTS', 'C. COMPANY-BY-COMPANY RESEARCH', 'D. FORECAST VERSUS ACTUAL SCORECARD', 'E. EARNINGS CALENDAR AND EARNINGS REPORTS', 'F. MACRO DEVELOPMENTS AND PORTFOLIO EXPOSURES', 'G. THESIS CHANGES AND ISSUES TO REVIEW', 'H. UPCOMING CATALYSTS', 'I. DATA FRESHNESS AND SOURCE LINKS')
    $order = @($secs | ForEach-Object { $md.IndexOf("## $_") })
    Check 'Sections A-I present in order' (-not ($order -contains -1) -and (($order | Sort-Object) -join ',') -eq ($order -join ','))
    $reg = Get-IEIRegister $dd
    $m2 = Get-IEIPortfolioMetrics (Get-IEIPositions $reg) $reg (Read-IEIJson $bp) $cfg
    $rows = @{}; foreach ($x in $m2.rows) { $rows[$x.ticker] = $x }
    Check 'Demerger applied from research: TESTFMCG 100 @ 300 -> +53.33%' ((Near $rows['TESTFMCG'].avgCost 300) -and (Near $rows['TESTFMCG'].returnSincePurchasePct 53.333))
    Check 'Demerged TESTHOTEL appears: 10 sh, +10%' ((Near $rows['TESTHOTEL'].quantity 10) -and (Near $rows['TESTHOTEL'].returnSincePurchasePct 10))
    Check 'Bonus applied from research: TESTBANK 100 @ 750, +9.33%' ((Near $rows['TESTBANK'].quantity 100) -and (Near $rows['TESTBANK'].returnSincePurchasePct 9.333))
    Check 'Period returns vs history' ((Near $rows['TESTFMCG'].periods['1W'] 3.371) -and (Near $rows['TESTFMCG'].periods['1M'] 4.545) -and (Near $rows['TESTFMCG'].periods['YTD'] 21.053))
    Check 'Relative to Nifty 50 (1M)' (Near $rows['TESTFMCG'].relative['^NSEI'] (4.5455 - 0.8065))
    Check 'TESTPOWER stale; TESTAUTO unavailable' ($rows['TESTPOWER'].priceLabel -eq 'STALE' -and $rows['TESTAUTO'].priceLabel -eq 'UNAVAILABLE')
    Check 'Portfolio Rs 1,93,000; unrealized +28,000' ((Near $m2.portfolio.totalValue 193000) -and (Near $m2.portfolio.unrealized 28000))
    Check 'Snapshot shows rupee values' ($md.Contains("${Rs}460.00 (VERIFIED CLOSE, 2026-11-18)") -and $md.Contains("${Rs}1,93,000.00"))
    Check 'Nifty and sector index columns' ($md.Contains('1M vs Nifty 50') -and $md.Contains('| Nifty FMCG |'))
    Check 'Scorecard: TESTBANK MIXED, TESTFMCG INSUFFICIENT DATA' (($r.statuses -contains 'TESTBANK=MIXED') -and ($r.statuses -contains 'TESTFMCG=INSUFFICIENT DATA'))
    Check 'Earnings table in crore with pp for margins' ($md.Contains("| NII | ${Rs}5,200 cr | ${Rs}5,000 cr (SYNTHETIC consensus) | +4.00% | +13.04% |") -and $md.Contains('| NIM | 3.50% | 3.60% (SYNTHETIC consensus) | -0.10 pp | -0.10 pp |'))
    Check 'GNPA without consensus not invented' ($md.Contains('| GNPA ratio | 1.30% | not verified | n/a | -0.20 pp |'))
    Check 'Scheduled-but-missing TESTPOWER results noted' ($md -like '*TESTPOWER Q2 FY27 results scheduled today*not yet available*')
    Check 'Street Read style context and view lines' ($md.Contains('[CONTEXT] TESTBANK is a SYNTHETIC private lender') -and $md.Contains('[VIEW - interpretation] I would not read too much'))
    Check 'Macro exposure lines' ($md.Contains('Exposure - TESTPOWER (positive)'))
    Check 'SEBI disclaimer, IST stamps' ($md.Contains('not SEBI-registered investment advice') -and $md.Contains('18:35 IST'))
    Check 'No unconditional buy/sell language' (-not ($md -match '(?i)\b(you should|strong) (buy|sell)\b'))
    $st = Read-IEIJson (Join-Path $dd 'state.json')
    Check 'State advanced' ($st.lastReportSession -eq '2026-11-18')
    $r2 = Invoke-IEIDailyRun -DataDir $dd -BundlePath $bp -Decision $dec -NowUtc $now
    Check 'Re-run: alerts not repeated, actions not double-applied' (@($r2.alerts).Count -eq 0 -and (Near ((Get-IEIPositions (Get-IEIRegister $dd))['TESTBANK'].quantity) 100))

    Group 'Holiday notice and package hygiene'
    $hd = Get-IEIRunDecision -NowUtc (Utc '2026-11-24T13:05:00Z') -State @{ lastReportSession = '2026-11-23' } -Config $cfg
    $hn = New-IEIHolidayNotice -DataDir $dd -Decision $hd
    Check 'Holiday notice text' ($hn -like '*NSE and BSE are closed today: Prakash Gurpurb*')
    $bad = @(Get-ChildItem -LiteralPath $root -Recurse -File | Where-Object { $_.Name -in @('portfolio.json', 'thesis.json', 'state.json', 'evaluations.jsonl') })
    Check 'Package has no portfolio/state files' ($bad.Count -eq 0)
} finally {
    if (Test-Path $tmp) { Remove-Item -Recurse -Force $tmp }
}
Write-Host "`n$script:pass passed, $($script:fail.Count) failed"
if ($script:fail.Count) { $script:fail | ForEach-Object { Write-Host "  - $_" -ForegroundColor Red }; exit 1 }
exit 0
