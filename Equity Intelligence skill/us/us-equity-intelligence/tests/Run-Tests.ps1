<#
  Self-contained test suite (no Pester needed). All data is SYNTHETIC.
  Run:  powershell -NoProfile -ExecutionPolicy Bypass -File tests/Run-Tests.ps1
#>
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
Import-Module (Join-Path $root 'scripts/UEI.Core.psm1') -DisableNameChecking -Force
Import-Module (Join-Path $root 'scripts/UEI.Analysis.psm1') -DisableNameChecking -Force
Import-Module (Join-Path $root 'scripts/UEI.Report.psm1') -DisableNameChecking -Force

$script:pass = 0; $script:fail = @(); $script:group = ''
function Group($n) { $script:group = $n; Write-Host "`n== $n" -ForegroundColor Cyan }
function Check([string]$name, [bool]$cond, $detail = '') {
    if ($cond) { $script:pass++; Write-Host "  ok   $name" }
    else { $script:fail += "[$script:group] $name $detail"; Write-Host "  FAIL $name $detail" -ForegroundColor Red }
}
function Near($a, $b, $tol = 0.01) { return ($null -ne $a -and [math]::Abs([double]$a - [double]$b) -le $tol) }
function Utc([string]$s) { return [datetime]::Parse($s, [Globalization.CultureInfo]::InvariantCulture, [Globalization.DateTimeStyles]::AdjustToUniversal -bor [Globalization.DateTimeStyles]::AssumeUniversal) }

$cfg = Get-UEIDefaultConfig
$tmp = Join-Path ([IO.Path]::GetTempPath()) ("uei-test-" + [guid]::NewGuid().ToString('N').Substring(0, 8))
$fx = Join-Path $PSScriptRoot 'fixtures'

try {
    # ------------------------------------------------------------------ calendar
    Group 'Market calendar and holidays'
    $h2026 = @(Get-UEIHolidays 2026 $cfg | ForEach-Object { Format-UEIDate $_.date } | Sort-Object)
    $exp2026 = @('2026-01-01', '2026-01-19', '2026-02-16', '2026-04-03', '2026-05-25', '2026-06-19', '2026-07-03', '2026-09-07', '2026-11-26', '2026-12-25')
    Check '2026 NYSE holidays match published schedule' (($h2026 -join ',') -eq ($exp2026 -join ',')) ($h2026 -join ',')
    Check 'Good Friday 2025 = Apr 18' ((Get-UEIHolidayName ([datetime]'2025-04-18') $cfg) -eq 'Good Friday')
    Check 'Jan 1 2022 on Saturday: Dec 31 2021 stays open' (Test-UEITradingDay ([datetime]'2021-12-31') $cfg)
    Check 'Christmas 2027 (Sat) observed Fri Dec 24' (-not (Test-UEITradingDay ([datetime]'2027-12-24') $cfg))
    Check 'Ad-hoc closure 2025-01-09 honoured' (-not (Test-UEITradingDay ([datetime]'2025-01-09') $cfg))
    Check 'Day after Thanksgiving 2026 early close' ((Get-UEIEarlyClose ([datetime]'2026-11-27') $cfg) -eq '13:00')
    Check 'Christmas Eve 2026 (Thu) early close' ((Get-UEIEarlyClose ([datetime]'2026-12-24') $cfg) -eq '13:00')
    Check 'Ordinary day has no early close' ($null -eq (Get-UEIEarlyClose ([datetime]'2026-11-18') $cfg))

    # ------------------------------------------------------------------ scheduling gate
    Group 'Scenario: ordinary trading day / weekend / holiday / DST'
    $d = Get-UEIRunDecision -NowUtc (Utc '2026-11-18T23:35:00Z') -State @{ lastReportSession = '2026-11-17' } -Config $cfg
    Check 'Wed 18:35 EST -> full report for 2026-11-18' ($d.action -eq 'full-report' -and $d.sessionDate -eq '2026-11-18' -and -not $d.catchUp) ($d | ConvertTo-Json -Compress)
    $d = Get-UEIRunDecision -NowUtc (Utc '2026-11-18T23:35:00Z') -State @{ lastReportSession = '2026-11-18' } -Config $cfg
    Check 'Second firing same evening -> skip (no duplicate)' ($d.action -eq 'skip')
    $d = Get-UEIRunDecision -NowUtc (Utc '2026-11-21T15:00:00Z') -State @{ lastReportSession = '2026-11-20' } -Config $cfg
    Check 'Saturday -> skip with weekend reason' ($d.action -eq 'skip' -and $d.reason -like 'Weekend*') $d.reason
    $d = Get-UEIRunDecision -NowUtc (Utc '2026-11-22T23:40:00Z') -State @{ lastReportSession = '2026-11-20' } -Config $cfg
    Check 'Sunday evening -> skip' ($d.action -eq 'skip')
    $d = Get-UEIRunDecision -NowUtc (Utc '2026-11-26T23:40:00Z') -State @{ lastReportSession = '2026-11-25' } -Config $cfg
    Check 'Thanksgiving -> holiday notice' ($d.action -eq 'holiday-notice' -and $d.holiday -eq 'Thanksgiving Day') ($d | ConvertTo-Json -Compress)
    $d = Get-UEIRunDecision -NowUtc (Utc '2026-11-26T23:40:00Z') -State @{ lastReportSession = '2026-11-25'; lastHolidayNotice = '2026-11-26' } -Config $cfg
    Check 'Holiday notice not repeated' ($d.action -eq 'skip')
    $d = Get-UEIRunDecision -NowUtc (Utc '2026-11-27T23:40:00Z') -State @{ lastReportSession = '2026-11-25' } -Config $cfg
    Check 'Early-close Friday report flagged 13:00' ($d.action -eq 'full-report' -and $d.earlyClose -eq '13:00')
    $d = Get-UEIRunDecision -NowUtc (Utc '2026-11-18T22:00:00Z') -State @{ lastReportSession = '2026-11-17' } -Config $cfg
    Check '17:00 ET -> not due yet' ($d.action -eq 'skip' -and $d.reason -like '*not due*') $d.reason
    $d = Get-UEIRunDecision -NowUtc (Utc '2026-11-18T22:00:00Z') -State @{ lastReportSession = '2026-11-16' } -Config $cfg
    Check 'Missed session -> catch-up report for 2026-11-17' ($d.action -eq 'full-report' -and $d.catchUp -and $d.sessionDate -eq '2026-11-17')
    $d = Get-UEIRunDecision -NowUtc (Utc '2026-11-18T22:00:00Z') -State @{} -Config $cfg
    Check 'First-ever run before 18:30 -> waits (no back-dated report)' ($d.action -eq 'skip')
    # IST machine: cron fires at 04:00 and 05:00 IST Tue-Sat. Exactly one must report.
    $estA = Get-UEIRunDecision -NowUtc (Utc '2026-11-18T22:30:00Z') -State @{ lastReportSession = '2026-11-17' } -Config $cfg  # 04:00 IST
    $estB = Get-UEIRunDecision -NowUtc (Utc '2026-11-18T23:30:00Z') -State @{ lastReportSession = '2026-11-17' } -Config $cfg  # 05:00 IST
    Check 'EST season: 04:00 IST skips, 05:00 IST (=18:30 EST) reports' ($estA.action -eq 'skip' -and $estB.action -eq 'full-report' -and -not $estB.etIsDst)
    $edtA = Get-UEIRunDecision -NowUtc (Utc '2026-07-15T22:30:00Z') -State @{ lastReportSession = '2026-07-14' } -Config $cfg  # 04:00 IST = 18:30 EDT
    $edtB = Get-UEIRunDecision -NowUtc (Utc '2026-07-15T23:30:00Z') -State @{ lastReportSession = '2026-07-15' } -Config $cfg  # 05:00 IST after report
    Check 'EDT season: 04:00 IST (=18:30 EDT) reports, 05:00 IST skips' ($edtA.action -eq 'full-report' -and $edtA.etIsDst -and $edtB.action -eq 'skip')
    $mon = Get-UEIRunDecision -NowUtc (Utc '2026-11-23T22:30:00Z') -State @{ lastReportSession = '2026-11-20' } -Config $cfg
    Check 'Monday 17:30 EST: Friday already reported -> skip' ($mon.action -eq 'skip')
    $dst = Get-UEIRunDecision -NowUtc (Utc '2026-03-09T22:31:00Z') -State @{ lastReportSession = '2026-03-06' } -Config $cfg
    Check 'Day after DST start: 22:31Z = 18:31 EDT -> report' ($dst.action -eq 'full-report' -and $dst.sessionDate -eq '2026-03-09')

    $ny = $(try { [TimeZoneInfo]::FindSystemTimeZoneById('Eastern Standard Time').Id } catch { 'America/New_York' })
    $in = $(try { [TimeZoneInfo]::FindSystemTimeZoneById('India Standard Time').Id } catch { 'Asia/Kolkata' })
    $uk = $(try { [TimeZoneInfo]::FindSystemTimeZoneById('GMT Standard Time').Id } catch { 'Europe/London' })
    Check 'Cron hint: New York machine -> 30 18 * * 1-5' (((Get-UEICronHint -LocalZoneId $ny).cron -join ';') -eq '30 18 * * 1-5')
    Check 'Cron hint: India machine -> 0 4,5 * * 2-6' (((Get-UEICronHint -LocalZoneId $in).cron -join ';') -eq '0 4,5 * * 2-6')
    Check 'Cron hint: UK machine covers DST mismatch weeks' (((Get-UEICronHint -LocalZoneId $uk).cron -join ';') -eq '30 22,23 * * 1-5') ((Get-UEICronHint -LocalZoneId $uk).cron -join ';')

    # ------------------------------------------------------------------ tickers
    Group 'Scenario: renamed ticker and normalisation'
    $t = ConvertTo-UEITicker 'FB'
    Check 'FB -> META with rename note' ($t.ticker -eq 'META' -and $t.renamedFrom -eq 'FB' -and $t.valid -and ($t.notes -join ' ') -like '*2022-06-09*')
    Check 'SQ -> XYZ' ((ConvertTo-UEITicker 'sq').ticker -eq 'XYZ')
    $t = ConvertTo-UEITicker 'NASDAQ:googl'
    Check 'NASDAQ:googl -> GOOGL class A' ($t.ticker -eq 'GOOGL' -and $t.shareClass -eq 'A' -and $t.exchangeHint -eq 'NASDAQ')
    Check 'BRK-B, brk/b, BRK B -> BRK.B' (((ConvertTo-UEITicker 'BRK-B').ticker -eq 'BRK.B') -and ((ConvertTo-UEITicker 'brk/b').ticker -eq 'BRK.B') -and ((ConvertTo-UEITicker 'BRK B').ticker -eq 'BRK.B'))
    Check '$aapl and AAPL.US -> AAPL' (((ConvertTo-UEITicker '$aapl').ticker -eq 'AAPL') -and ((ConvertTo-UEITicker 'AAPL.US').ticker -eq 'AAPL'))
    Check 'Delisted TWTR flagged invalid' (-not (ConvertTo-UEITicker 'TWTR').valid)
    Check 'Garbage rejected' (-not (ConvertTo-UEITicker 'NOT A TICKER 123').valid)
    $reg = [ordered]@{ securities = [ordered]@{}; transactions = @() }
    Add-UEITransaction -Register $reg -Ticker 'OLDT' -Type SNAPSHOT -Date '2026-01-02' -Quantity 10 -Price 20 | Out-Null
    Add-UEITransaction -Register $reg -Ticker 'OLDT' -Type RENAME -Date '2026-05-01' -NewTicker 'NEWT' | Out-Null
    $p = Get-UEIPositions $reg
    Check 'RENAME transaction re-keys position, keeps cost basis' ($p.Contains('NEWT') -and -not $p.Contains('OLDT') -and (Near $p['NEWT'].costBasis 200))

    # ------------------------------------------------------------------ register
    Group 'Register: transactions, never invent values'
    $reg = [ordered]@{ securities = [ordered]@{}; transactions = @() }
    Add-UEITransaction -Register $reg -Ticker 'TSTX' -Type BUY -Date '2026-01-05' -Quantity 10 -Price 100 | Out-Null
    Add-UEITransaction -Register $reg -Ticker 'TSTX' -Type BUY -Date '2026-02-05' -Quantity 10 -Price 120 | Out-Null
    Add-UEITransaction -Register $reg -Ticker 'TSTX' -Type SELL -Date '2026-03-05' -Quantity 5 -Price 130 | Out-Null
    $p = (Get-UEIPositions $reg)['TSTX']
    Check 'Weighted average cost 110, qty 15, realized +100' ((Near $p.avgCost 110) -and (Near $p.quantity 15) -and (Near $p.realizedPnl 100))
    Add-UEITransaction -Register $reg -Ticker 'TSTY' -Type WATCH -Date '2026-01-05' | Out-Null
    $p = (Get-UEIPositions $reg)['TSTY']
    Check 'Ticker-only holding: qty/cost stay null, flagged missing' ($null -eq $p.quantity -and $null -eq $p.avgCost -and ($p.missingFields -contains 'quantity'))
    Add-UEITransaction -Register $reg -Ticker 'TSTZ' -Type SNAPSHOT -Date '2026-01-05' -Quantity 10 -Price $null | Out-Null
    Add-UEITransaction -Register $reg -Ticker 'TSTZ' -Type BUY -Date '2026-02-05' -Quantity 5 -Price 50 | Out-Null
    $p = (Get-UEIPositions $reg)['TSTZ']
    Check 'Unknown original cost stays unknown after a later BUY' ($null -eq $p.avgCost -and (Near $p.quantity 15))

    # ------------------------------------------------------------------ split
    Group 'Scenario: stock split'
    $reg = [ordered]@{ securities = [ordered]@{}; transactions = @() }
    Add-UEITransaction -Register $reg -Ticker 'TSTB' -Type SNAPSHOT -Date '2026-01-02' -Quantity 10 -Price 500 -PurchaseDate '2025-01-10' | Out-Null
    Add-UEITransaction -Register $reg -Ticker 'TSTB' -Type SPLIT -Date '2026-06-10' -Ratio 4 -Source 'SYNTHETIC 8-K' -Verified $true | Out-Null
    $dup = Add-UEITransaction -Register $reg -Ticker 'TSTB' -Type SPLIT -Date '2026-06-10' -Ratio 4 -Source 'SYNTHETIC 8-K' -Verified $true
    $p = (Get-UEIPositions $reg)['TSTB']
    Check '4-for-1: 10 @ 500 -> 40 @ 125, cost basis unchanged' ((Near $p.quantity 40) -and (Near $p.avgCost 125) -and (Near $p.costBasis 5000))
    Check 'Split is idempotent' ($null -eq $dup -and @($reg.transactions | Where-Object { $_.type -eq 'SPLIT' }).Count -eq 1)
    $reg2 = [ordered]@{ securities = [ordered]@{}; transactions = @() }
    Add-UEITransaction -Register $reg2 -Ticker 'TSTB' -Type SPLIT -Date '2026-06-10' -Ratio 4 -Source 'x' -Verified $true | Out-Null
    Add-UEITransaction -Register $reg2 -Ticker 'TSTB' -Type SNAPSHOT -Date '2026-07-01' -Quantity 40 -Price 125 | Out-Null
    $p = (Get-UEIPositions $reg2)['TSTB']
    Check 'Snapshot supplied after split is not adjusted twice' ((Near $p.quantity 40) -and (Near $p.avgCost 125))

    # ------------------------------------------------------------------ thesis register
    Group 'Thesis register: original immutable, revisions separate'
    $ts = [ordered]@{ theses = [ordered]@{} }
    $orig = [ordered]@{ statement = 'SYNTHETIC: cloud migration drives 25% growth'; sourceDate = '2025-03-03'
        forecasts = @([ordered]@{ metric = 'revenue_growth_yoy'; period = 'Q3 FY2026'; value = 25; unit = 'pct'; sourceDate = '2025-03-03' }) }
    Set-UEIOriginalThesis -Store $ts -Ticker 'TSTA' -Thesis $orig | Out-Null
    $threw = $false; try { Set-UEIOriginalThesis -Store $ts -Ticker 'TSTA' -Thesis $orig | Out-Null } catch { $threw = $true }
    Check 'Second original write refused' $threw
    Add-UEIThesisRevision -Store $ts -Ticker 'TSTA' -Changes @{ forecasts = @(@{ metric = 'revenue_growth_yoy'; period = 'Q3 FY2026'; value = 22; unit = 'pct' }) } -Reason 'SYNTHETIC: lowered after Q2' -SourceDate '2026-08-01' | Out-Null
    $e = $ts.theses['TSTA']
    Check 'Original forecast preserved after revision' ($e.original.forecasts[0].value -eq 25)
    $lf = Get-UEILatestForecasts $e
    Check 'Latest forecast uses revision with provenance' ($lf[0].value -eq 22 -and $lf[0].provenance -like 'revision 2026-08-01')
    Check 'Integrity hash verifies' (Test-UEIThesisIntegrity $e)
    $e.original.statement = 'edited with hindsight'
    Check 'Tampering with original is detected' (-not (Test-UEIThesisIntegrity $e))

    # ------------------------------------------------------------------ variance & status
    Group 'Variance convention and thesis status'
    $v = Get-UEIVariance 25 27 'pct'
    Check 'Percent metrics -> percentage points' ($v.unit -eq 'pp' -and (Near $v.variance 2))
    $v = Get-UEIVariance 1.00 1.05 'USD/share'
    Check 'Currency metrics -> % difference' ($v.unit -eq '%' -and (Near $v.variance 5))
    $v = Get-UEIVariance 100 110 'USDm' $false
    Check 'Lower-is-better metric: overshoot counts against' ($v.performance -lt 0)
    $entry = [ordered]@{ original = [ordered]@{ statement = 's'; recordedAt = '2026-01-01T00:00:00Z'; forecasts = @(@{ metric = 'fcf_margin'; period = 'FY2026'; value = 20; unit = 'pct' }); invalidationCriteria = @(@{ metric = 'fcf_margin'; operator = '<'; value = 10 }) }; revisions = @() }
    $entry.original.integrity = 'skip'
    $c = Get-UEIThesisScorecard 'TSTQ' $entry @{ TSTQ = @(@{ metric = 'fcf_margin'; period = 'FY2026'; value = 8; unit = 'pct' }) } @{} $cfg
    Check 'Breached recipient criterion -> INVALIDATED (flagged for confirmation)' ($c.status -eq 'INVALIDATED' -and ($c.notes -join ' ') -like '*confirm*')

    Group 'Scenario: incomplete investment thesis'
    $inc = [ordered]@{ original = [ordered]@{ statement = 'SYNTHETIC: bundling lifts retention'; recordedAt = '2026-01-01T00:00:00Z'; forecasts = @(); invalidationCriteria = @() }; revisions = @() }
    $inc.original.integrity = 'skip'
    $c = Get-UEIThesisScorecard 'TSTD' $inc @{} @{} $cfg
    Check 'Statement without forecasts -> INSUFFICIENT DATA + request note' ($c.status -eq 'INSUFFICIENT DATA' -and ($c.notes -join ' ') -like '*no numeric forecasts*')
    $c = Get-UEIThesisScorecard 'TSTD' $inc @{} @{ TSTD = @{ qualitativeStatus = 'MIXED'; supporting = @('a'); challenging = @('b') } } $cfg
    Check 'Evidenced qualitative assessment accepted and labelled' ($c.status -eq 'MIXED' -and $c.basis -like 'qualitative*')
    $c = Get-UEIThesisScorecard 'TSTD' $inc @{} @{ TSTD = @{ qualitativeStatus = 'ON TRACK' } } $cfg
    Check 'Unevidenced qualitative claim rejected' ($c.status -eq 'INSUFFICIENT DATA')
    $none = [ordered]@{ original = $null; revisions = @(); draftFramework = (New-UEIDraftFramework 'TSTC' 'SYNTHETIC Gamma' 'Consumer Discretionary') }
    $c = Get-UEIThesisScorecard 'TSTC' $none @{} @{} $cfg
    Check 'No thesis -> INSUFFICIENT DATA with DRAFT framework clearly labelled' ($c.status -eq 'INSUFFICIENT DATA' -and $c.draft.label -like 'DRAFT*NOT the recipient*')

    # ------------------------------------------------------------------ earnings math
    Group 'Earnings math'
    $s = Get-UEIEarningsSurprise 1.05 1.00
    Check 'EPS surprise +5%' ($s.available -and (Near $s.surprisePct 5))
    $s = Get-UEIEarningsSurprise 0.95 $null
    Check 'Missing consensus -> no surprise invented' (-not $s.available -and $s.note -like '*not verified*')
    Check 'YoY growth' (Near (Get-UEIGrowth 1250 1000) 25)
    $g = Get-UEIValuationGrid -Eps 2 -CenterMultiple 30 -Price 60
    Check 'Valuation grid centre = price at 30x * $2' ((Near $g.rows[1].cells[1].implied 60) -and (Near $g.rows[1].cells[1].vsPricePct 0))

    # ------------------------------------------------------------------ import
    Group 'Onboarding: CSV, XLSX, ticker-only'
    $dd = Join-Path $tmp 'data'
    Initialize-UEIDataDir $dd | Out-Null
    $sum = Import-UEIHoldings -Path (Join-Path $fx 'synthetic-holdings.csv') -DataDir $dd -AsOf '2026-01-02'
    Check 'CSV imported 5 holdings incl. renamed FB->META' (@($sum.imported).Count -eq 5 -and ($sum.imported -contains 'META') -and ($sum.imported -contains 'TSTB'))
    Check 'Broker display price column ignored with warning' (($sum.warnings -join ' ') -like '*Ignored broker-display columns (Market Price)*')
    Check 'Thesis column recorded as original thesis' ($sum.thesesRecorded -contains 'TSTD')
    $reg = Get-UEIRegister $dd
    $pos = Get-UEIPositions $reg
    Check 'Ticker-only row stored as WATCH with nothing invented' ($null -eq $pos['TSTC'].quantity -and $null -eq $pos['TSTC'].avgCost)
    Check 'Former ticker kept on security record' (@($reg.securities['META'].formerTickers) -contains 'FB')
    # build a tiny xlsx with inline strings
    Add-Type -AssemblyName System.IO.Compression; Add-Type -AssemblyName System.IO.Compression.FileSystem
    $xl = Join-Path $tmp 'h.xlsx'
    $z = [IO.Compression.ZipFile]::Open($xl, 'Create')
    $sheet = '<?xml version="1.0" encoding="UTF-8"?><worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData>' +
    '<row r="1"><c r="A1" t="inlineStr"><is><t>Symbol</t></is></c><c r="B1" t="inlineStr"><is><t>Shares</t></is></c><c r="C1" t="inlineStr"><is><t>Average Cost</t></is></c></row>' +
    '<row r="2"><c r="A2" t="inlineStr"><is><t>TSTE</t></is></c><c r="B2"><v>12.5</v></c><c r="C2"><v>40</v></c></row></sheetData></worksheet>'
    $w = New-Object IO.StreamWriter($z.CreateEntry('xl/worksheets/sheet1.xml').Open()); $w.Write($sheet); $w.Dispose(); $z.Dispose()
    $rows = Read-UEIXlsx $xl
    Check 'XLSX reader parses headers and numbers' ($rows.Count -eq 1 -and $rows[0]['Symbol'] -eq 'TSTE' -and $rows[0]['Shares'] -eq '12.5')
    $sx = Import-UEIRecords -Records $rows -DataDir (Join-Path $tmp 'xl-data') -AsOf '2026-01-02'
    Check 'XLSX holdings imported' ($sx.imported -contains 'TSTE')
    $nl = Import-UEIRecords -Records @(@{ Ticker = 'TSTF'; Invested = '1,000'; Qty = '40' }) -DataDir (Join-Path $tmp 'nl-data') -AsOf '2026-01-02'
    $pf = (Get-UEIPositions (Get-UEIRegister (Join-Path $tmp 'nl-data')))['TSTF']
    Check 'Avg cost derived only from supplied invested/qty' (Near $pf.avgCost 25)

    # ------------------------------------------------------------------ full pipeline
    Group 'Scenario: ordinary trading day + earnings day + split + missing data (full pipeline)'
    $ts = Get-UEIThesisStore $dd
    Set-UEIOriginalThesis -Store $ts -Ticker 'TSTA' -Thesis ([ordered]@{ statement = 'SYNTHETIC: platform consolidation sustains 25% growth with 30% operating margin'; sourceDate = '2025-03-03'; targetPrice = 75; horizon = '3 years'
            forecasts = @([ordered]@{ metric = 'revenue_growth_yoy'; period = 'Q3 FY2026'; value = 25; unit = 'pct'; sourceDate = '2025-03-03' },
                [ordered]@{ metric = 'operating_margin'; period = 'Q3 FY2026'; value = 30; unit = 'pct'; sourceDate = '2025-03-03' },
                [ordered]@{ metric = 'eps_adjusted'; period = 'Q3 FY2026'; value = 1.00; unit = 'USD/share'; sourceDate = '2025-03-03' }) }) | Out-Null
    Set-UEIOriginalThesis -Store $ts -Ticker 'TSTB' -Thesis ([ordered]@{ statement = 'SYNTHETIC: share gains in accelerators'; sourceDate = '2025-01-10'
            forecasts = @([ordered]@{ metric = 'revenue'; period = 'Q3 FY2026'; value = 2000; unit = 'USDm'; sourceDate = '2025-01-10' },
                [ordered]@{ metric = 'gross_margin'; period = 'Q3 FY2026'; value = 60; unit = 'pct'; sourceDate = '2025-01-10' }) }) | Out-Null
    Save-UEIThesisStore $ts $dd
    $bundlePath = Join-Path $fx 'synthetic-bundle-2026-11-18.json'
    $now = Utc '2026-11-18T23:35:00Z'
    $dec = Get-UEIRunDecision -NowUtc $now -State (Read-UEIJson (Join-Path $dd 'state.json') @{}) -Config $cfg
    $r = Invoke-UEIDailyRun -DataDir $dd -BundlePath $bundlePath -Decision $dec -NowUtc $now
    $md = $r.markdown
    $em = [char]0x2014
    Check 'Report title uses required format' ($md.StartsWith("# US PORTFOLIO DAILY INTELLIGENCE $em 2026-11-18"))
    $secs = @('A. PORTFOLIO SNAPSHOT', 'B. FIVE MOST IMPORTANT DEVELOPMENTS', 'C. COMPANY-BY-COMPANY RESEARCH', 'D. FORECAST VERSUS ACTUAL SCORECARD', 'E. EARNINGS CALENDAR AND EARNINGS REPORTS', 'F. MACRO DEVELOPMENTS AND PORTFOLIO EXPOSURES', 'G. THESIS CHANGES AND ISSUES TO REVIEW', 'H. UPCOMING CATALYSTS', 'I. DATA FRESHNESS AND SOURCE LINKS')
    $order = @($secs | ForEach-Object { $md.IndexOf("## $_") })
    Check 'All sections A-I present in order' (-not ($order -contains -1) -and (($order | Sort-Object) -join ',') -eq ($order -join ','))
    Check 'Snapshot header columns exact' ($md -like '*| Ticker | Last verified price | Daily change | Return since purchase | Weight | Thesis status |*')
    $rows = @{}
    $m2 = Get-UEIPortfolioMetrics (Get-UEIPositions (Get-UEIRegister $dd)) (Get-UEIRegister $dd) (Read-UEIJson $bundlePath) $cfg
    foreach ($x in $m2.rows) { $rows[$x.ticker] = $x }
    Check 'TSTA: value 6000, +20% since purchase, daily +3.45%' ((Near $rows['TSTA'].marketValue 6000) -and (Near $rows['TSTA'].returnSincePurchasePct 20) -and (Near $rows['TSTA'].dailyPct 3.448))
    Check 'TSTA period returns 1W/1M/3M/YTD' ((Near $rows['TSTA'].periods['1W'] 5.263) -and (Near $rows['TSTA'].periods['1M'] 9.091) -and (Near $rows['TSTA'].periods['3M'] 25) -and (Near $rows['TSTA'].periods['YTD'] 50))
    Check 'TSTB split applied from bundle corporate action: 40 sh, +20%' ((Near $rows['TSTB'].quantity 40) -and (Near $rows['TSTB'].returnSincePurchasePct 20))
    Check 'Insufficient history -> period return null, not extrapolated' ($null -eq $rows['TSTB'].periods['1M'])
    Check 'META dividend included in total return (50.26%)' ((Near $rows['META'].totalReturnPct 50.2625) -and (Near $rows['META'].returnSincePurchasePct 50))
    Check 'Single-source close labelled' ($rows['META'].priceLabel -eq 'CLOSE (single source)')
    Check 'TSTD stale price labelled STALE, no daily change' ($rows['TSTD'].priceLabel -eq 'STALE' -and $null -eq $rows['TSTD'].dailyChange)
    Check 'TSTC missing price -> UNAVAILABLE, no P/L' ($rows['TSTC'].priceLabel -eq 'UNAVAILABLE' -and $null -eq $rows['TSTC'].marketValue)
    Check 'Weights over valued subset (4 of 5), TSTA 39.22%' ((Near $rows['TSTA'].weightPct 39.2157) -and $m2.portfolio.weightsBasis -like '*4 of 5*')
    Check 'Portfolio total 15,300; unrealized +2,700; HHI 0.331' ((Near $m2.portfolio.totalValue 15300) -and (Near $m2.portfolio.unrealized 2700) -and (Near $m2.portfolio.hhi 0.331 0.001))
    Check 'Relative performance vs SPY and sector ETF' ((Near $rows['TSTA'].relative['SPY'] (9.0909 - 1.6949)) -and $rows['TSTA'].relative.Contains('XLK'))
    Check 'Statuses: TSTA ON TRACK, TSTB UNDER PRESSURE, TSTD/META/TSTC INSUFFICIENT DATA' (($r.statuses -contains 'TSTA=ON TRACK') -and ($r.statuses -contains 'TSTB=UNDER PRESSURE') -and ($r.statuses -contains 'TSTD=INSUFFICIENT DATA') -and ($r.statuses -contains 'META=INSUFFICIENT DATA'))
    Check 'Earnings day: TSTA report rendered with revenue surprise +4.17%' ($md -like '*### Earnings: TSTA Q3 FY2026*' -and $md -like '*| revenue | $1.25 bn | $1.20 bn (SYNTHETIC consensus provider) | +4.17% | +27.55% |*')
    Check 'GAAP EPS without consensus shows not verified' ($md -like '*| epsGaap | $0.95 | not verified | n/a |*')
    Check 'Empty call takeaways not invented' ($md -like '*Earnings-call takeaways (verified transcript content only): not available / not verified.*')
    Check 'Scheduled-but-missing TSTD results noted' ($md -like '*TSTD Q3 FY2026 results scheduled today*not yet available*')
    Check 'After-hours quote labelled separately' ($md -like '*After-hours TSTA: $63.10*AFTER-HOURS*')
    Check 'Facts, reactions and interpretation separated' ($md.Contains('[FACT] Revenue $1.25bn') -and $md.Contains('[MARKET REACTION] Shares +5.2%') -and $md.Contains('[INTERPRETATION - causal mechanism]'))
    Check 'Draft framework shown for holdings without thesis' ($md.Contains('[DRAFT] DRAFT - suggested research framework'))
    Check 'Missing-data requests listed in G' ($md.Contains('TSTC: missing quantity, average cost, purchase date'))
    Check 'Valuation grid rendered as SCENARIO' ($md.Contains('[SCENARIO] Valuation sensitivity'))
    Check 'Pre-snapshot dividends caveat shown' ($md.Contains('any earlier dividends are not included'))
    Check 'No unconditional buy/sell language' (-not ($md -match '(?i)\b(you should|strong) (buy|sell)\b'))
    Check 'Concentration + earnings alerts raised' ((@($r.alerts | Where-Object { $_.type -eq 'concentration' }).Count -eq 2) -and (@($r.alerts | Where-Object { $_.type -eq 'earnings-today' }).Count -eq 2))
    Check 'Report file written' (Test-Path (Join-Path $dd 'reports/2026-11-18.md'))
    $st = Read-UEIJson (Join-Path $dd 'state.json')
    Check 'State advanced to 2026-11-18' ($st.lastReportSession -eq '2026-11-18')
    $d2 = Get-UEIRunDecision -NowUtc (Utc '2026-11-18T23:50:00Z') -State $st -Config $cfg
    Check 'Post-run duplicate firing skipped' ($d2.action -eq 'skip')
    $r2 = Invoke-UEIDailyRun -DataDir $dd -BundlePath $bundlePath -Decision $dec -NowUtc $now
    Check 'Re-run same session: alerts not re-issued' (@($r2.alerts).Count -eq 0)
    $es = Read-UEIJson (Join-Path $dd 'earnings.json')
    Check 'Earnings event marked analyzed' (@($es.events | Where-Object { $_.ticker -eq 'TSTA' -and $_.analyzed }).Count -eq 1)

    Group 'Next day: change detection'
    $b2 = Read-UEIJson $bundlePath
    $b2.sessionDate = '2026-11-19'
    foreach ($k in @($b2.prices.Keys)) { $b2.prices[$k].asOf = '2026-11-19T16:00:00-05:00' }
    $b2.prices['TSTA'].price = 54.0; $b2.prices['TSTA'].prevClose = 60.0
    foreach ($a in $b2.actuals['TSTA']) { if ($a.metric -eq 'operating_margin') { $a.value = 26.0 } }
    $b2.earningsReports = @()
    $b2p = Join-Path $tmp 'b2.json'; Write-UEIJson $b2p $b2
    $now2 = Utc '2026-11-19T23:35:00Z'
    $r3 = Invoke-UEIDailyRun -DataDir $dd -BundlePath $b2p -Decision (Get-UEIRunDecision -NowUtc $now2 -State (Read-UEIJson (Join-Path $dd 'state.json')) -Config $cfg) -NowUtc $now2
    Check 'Status change ON TRACK -> MIXED alerted' (@($r3.alerts | Where-Object { $_.type -eq 'status-change' -and $_.ticker -eq 'TSTA' -and $_.message -like '*ON TRACK -> MIXED*' }).Count -eq 1)
    Check 'Large move (-10%) alerted' (@($r3.alerts | Where-Object { $_.type -eq 'large-move' -and $_.ticker -eq 'TSTA' }).Count -eq 1)
    Check 'Change since last report shown' ($r3.markdown -like '*price -10.00% since the 2026-11-18 report*')
    Check 'History holds every evaluation (3 runs)' ((Read-UEIJsonLines (Join-Path $dd 'history/evaluations.jsonl')).Count -eq 3)

    Group 'Street Read storytelling and writing standard'
    Check 'Development renders [CONTEXT] before [FACT]' ($md -match '\[CONTEXT\] TSTA is a SYNTHETIC software company[^\r\n]*\r?\n\s*- \[FACT\] Revenue \$1\.25bn')
    Check 'View and other side rendered' ($md.Contains('[VIEW - interpretation] I would not read too much into the guide raise alone') -and $md.Contains('[OTHER SIDE] Sales spend grew faster'))
    Check 'Number to remember and terms rendered' ($md.Contains('Number to remember: **+27.6%**') -and $md.Contains('Terms: **RPO** - Remaining performance obligations'))
    Check 'Header lists [CONTEXT] and [VIEW] labels' ($md.Contains('[CONTEXT] background') -and $md.Contains('[VIEW] stated stance'))
    $fxb = Read-UEIJson (Join-Path $fx 'synthetic-bundle-2026-11-18.json')
    $lp = @(Test-UEIWritingStyle $fxb)
    Check 'Lint returns a flat list (one entry per problem)' ($lp.Count -eq 2 -and $lp[0] -is [string])
    Check 'Lint flags medium-impact item missing context and view' ((@($lp | Where-Object { $_ -like '*TSTB*missing context*' }).Count -eq 1) -and (@($lp | Where-Object { $_ -like '*TSTB*missing view*' }).Count -eq 1))
    Check 'Lint passes the complete TSTA story' (@($lp | Where-Object { $_ -like '*TSTA*' }).Count -eq 0)
    $em = [string][char]0x2014
    $bad1 = @{ developments = @(@{ ticker = 'TSTX'; headline = 'x'; impact = 'low'; fact = "Revenue rose 5%${em}a pivotal quarter. Moreover the deal was approved by the board and was signed by the CEO and was announced by the company."; view = ('word ' * 120) }) }
    $lb = @(Test-UEIWritingStyle $bad1)
    Check 'Lint flags em dash' (@($lb | Where-Object { $_ -like '*dash used as punctuation*' }).Count -eq 1)
    Check 'Lint flags banned words (pivotal, moreover)' ((@($lb | Where-Object { $_ -like "*banned phrase 'pivotal'*" }).Count -eq 1) -and (@($lb | Where-Object { $_ -like "*banned phrase 'Moreover'*" }).Count -eq 1))
    Check 'Lint flags passive voice and long view' ((@($lb | Where-Object { $_ -like "*passive 'by'*" }).Count -eq 1) -and (@($lb | Where-Object { $_ -like '*view is 120 words*' }).Count -eq 1))
    $long = @{ developments = @(@{ ticker = 'TSTY'; headline = 'y'; impact = 'low'; fact = (('one ' * 30).Trim() + '. Short line here.') }) }
    Check 'Lint flags sentence over 28 words' (@(Test-UEIWritingStyle $long | Where-Object { $_ -like '*over 28 words*' }).Count -eq 1)
    Check 'Abbreviations (U.S., Inc.) do not split sentences' (@(Get-UEISentences 'The U.S. unit of Acme Inc. grew. It sold more.').Count -eq 2)
    $mac = @{ macro = @(@{ topic = 'Fed'; impact = 'high'; fact = 'The Fed held rates.' }) }
    Check 'Lint asks high-impact macro to teach context first' (@(Test-UEIWritingStyle $mac | Where-Object { $_ -like '*macro #1*missing context*' }).Count -eq 1)

    Group 'Holiday notice and package hygiene'
    $hd = Get-UEIRunDecision -NowUtc (Utc '2026-11-26T23:40:00Z') -State @{ lastReportSession = '2026-11-25' } -Config $cfg
    $hn = New-UEIHolidayNotice -DataDir $dd -Decision $hd
    Check 'Holiday notice states market closed, no snapshot' ($hn -like '*markets are closed today: Thanksgiving Day*no portfolio snapshot*')
    $bad = @(Get-ChildItem -LiteralPath $root -Recurse -File | Where-Object { $_.Name -in @('portfolio.json', 'thesis.json', 'state.json', 'evaluations.jsonl') })
    Check 'Skill package contains no portfolio/state data files' ($bad.Count -eq 0)
    $fixtureText = (Get-ChildItem -LiteralPath $fx -File | ForEach-Object { [IO.File]::ReadAllText($_.FullName) }) -join "`n"
    Check 'Fixtures are marked SYNTHETIC' ($fixtureText -like '*SYNTHETIC*')
} finally {
    if (Test-Path $tmp) { Remove-Item -Recurse -Force $tmp }
}

Write-Host "`n$script:pass passed, $($script:fail.Count) failed"
if ($script:fail.Count) { $script:fail | ForEach-Object { Write-Host "  - $_" -ForegroundColor Red }; exit 1 }
exit 0
