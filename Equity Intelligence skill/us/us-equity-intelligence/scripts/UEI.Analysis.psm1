# UEI.Analysis.psm1 - metrics, thesis scorecard, earnings math, valuation sensitivities
Import-Module (Join-Path $PSScriptRoot 'UEI.Core.psm1') -DisableNameChecking

$script:Inv = [System.Globalization.CultureInfo]::InvariantCulture

# ---------------------------------------------------------------- price freshness & period returns
function Get-UEIPriceLabel {
    <#
      Classifies a price record from the research bundle.
      session: regular-close | after-hours | pre-market | delayed-intraday | intraday
    #>
    param($PriceRec, [datetime]$SessionDate)
    if (-not $PriceRec -or $null -eq (ConvertTo-UEINumber (Get-UEIProp $PriceRec 'price'))) { return 'UNAVAILABLE' }
    $asOf = ConvertTo-UEIDate (Get-UEIProp $PriceRec 'asOf')
    if (-not $asOf) { return 'UNAVAILABLE' }
    if ($asOf -lt $SessionDate.Date) { return 'STALE' }
    switch ([string](Get-UEIProp $PriceRec 'session' '')) {
        'regular-close' { if (Get-UEIProp $PriceRec 'verified' $false) { return 'VERIFIED CLOSE' } else { return 'CLOSE (single source)' } }
        'after-hours' { return 'AFTER-HOURS' }
        'pre-market' { return 'PRE-MARKET' }
        'delayed-intraday' { return 'DELAYED INTRADAY' }
        default { return 'UNLABELLED - treat as unverified' }
    }
}

function Get-UEICloseOnOrBefore {
    param($History, [datetime]$Date)
    $best = $null
    foreach ($h in @($History)) {
        if (-not $h) { continue }
        $d = ConvertTo-UEIDate $h.date
        if ($d -and $d -le $Date -and ($null -eq $best -or $d -gt $best.d)) { $best = @{ d = $d; close = (ConvertTo-UEINumber $h.close) } }
    }
    return $best
}

function Get-UEIPeriodReturns {
    # Uses split-adjusted closes from the bundle's history. Returns $null for any window the data cannot support.
    param($PriceRec, [datetime]$SessionDate)
    $res = [ordered]@{ '1W' = $null; '1M' = $null; '3M' = $null; 'YTD' = $null }
    $price = ConvertTo-UEINumber (Get-UEIProp $PriceRec 'price')
    $hist = @(Get-UEIProp $PriceRec 'history' @())
    if ($null -eq $price -or $hist.Count -eq 0) { return $res }
    $earliest = $null
    foreach ($h in $hist) { $d = ConvertTo-UEIDate $h.date; if ($d -and ($null -eq $earliest -or $d -lt $earliest)) { $earliest = $d } }
    $targets = [ordered]@{ '1W' = $SessionDate.AddDays(-7); '1M' = $SessionDate.AddMonths(-1); '3M' = $SessionDate.AddMonths(-3); 'YTD' = (New-Object DateTime $SessionDate.Year, 1, 1).AddDays(-1) }
    foreach ($k in $targets.Keys) {
        $t = $targets[$k]
        if ($t -lt $earliest) { continue }   # not enough history: never extrapolate
        $b = Get-UEICloseOnOrBefore $hist $t
        if ($b -and $b.close) { $res[$k] = ($price / $b.close - 1) * 100 }
    }
    return $res
}

# ---------------------------------------------------------------- portfolio metrics
function Get-UEIPortfolioMetrics {
    param($Positions, $Register, $Bundle, $Config)
    $session = ConvertTo-UEIDate $Bundle.sessionDate
    $rows = @()
    foreach ($tk in @($Positions.Keys)) {
        $p = $Positions[$tk]
        if ($p.closed) { continue }
        $sec = Get-UEIProp $Register.securities $tk
        $pr = Get-UEIProp $Bundle.prices $tk
        $label = Get-UEIPriceLabel $pr $session
        $price = $null; $prev = $null
        if ($label -ne 'UNAVAILABLE') { $price = ConvertTo-UEINumber $pr.price; $prev = ConvertTo-UEINumber (Get-UEIProp $pr 'prevClose') }
        $daily = $null; $dailyPct = $null
        if ($null -ne $price -and $null -ne $prev -and $prev -ne 0 -and $label -ne 'STALE') { $daily = $price - $prev; $dailyPct = ($price / $prev - 1) * 100 }
        $mv = $null; $unreal = $null; $unrealPct = $null; $totalRetPct = $null; $retNote = $null
        if ($null -ne $price -and $null -ne $p.quantity) { $mv = $price * $p.quantity }
        if ($null -ne $mv -and $null -ne $p.costBasis -and $p.costBasis -gt 0) {
            $unreal = $mv - $p.costBasis; $unrealPct = ($unreal / $p.costBasis) * 100
            $totalRetPct = (($mv + $p.cashDividends - $p.costBasis) / $p.costBasis) * 100
            if (-not $p.dividendsComplete) { $retNote = "Total return includes only verified dividends recorded after the supplied position snapshot ($($p.snapshotDate)); any earlier dividends are not included." }
        } elseif ($null -ne $price -and $null -ne $p.avgCost -and $p.avgCost -gt 0) {
            $unrealPct = ($price / $p.avgCost - 1) * 100
        }
        $ah = Get-UEIProp $pr 'afterHours'
        $rows += , ([ordered]@{
                ticker = $tk; name = (Get-UEIProp $sec 'name' $tk); sector = (Get-UEIProp $sec 'sector')
                quantity = $p.quantity; avgCost = $p.avgCost; costBasis = $p.costBasis; purchaseDate = $p.purchaseDate
                price = $price; priceAsOf = (Get-UEIProp $pr 'asOf'); priceLabel = $label; priceSource = (Get-UEIProp $pr 'source')
                afterHours = $ah; dailyChange = $daily; dailyPct = $dailyPct
                periods = (Get-UEIPeriodReturns $pr $session)
                marketValue = $mv; unrealized = $unreal; returnSincePurchasePct = $unrealPct; totalReturnPct = $totalRetPct; returnNote = $retNote
                cashDividends = $p.cashDividends; splitsApplied = $p.splitsApplied; suppliedWeightPct = $p.suppliedWeightPct
                missingFields = $p.missingFields; notes = $p.notes; weightPct = $null
            })
    }
    $valued = @($rows | Where-Object { $null -ne $_.marketValue })
    $total = 0.0; foreach ($r in $valued) { $total += $r.marketValue }
    $hhi = $null; $top1 = $null; $top3 = $null
    if ($total -gt 0) {
        $hhi = 0.0
        foreach ($r in $valued) { $r.weightPct = $r.marketValue / $total * 100; $hhi += [math]::Pow($r.weightPct / 100, 2) }
        $sorted = @($valued | Sort-Object { $_.weightPct } -Descending)
        $top1 = $sorted[0]
        $top3 = 0.0; foreach ($r in ($sorted | Select-Object -First 3)) { $top3 += $r.weightPct }
    }
    $cost = 0.0; $costCount = 0; $dayPnl = 0.0; $dayCount = 0
    foreach ($r in $valued) {
        if ($null -ne $r.costBasis) { $cost += $r.costBasis; $costCount++ }
        if ($null -ne $r.dailyChange -and $null -ne $r.quantity) { $dayPnl += $r.dailyChange * $r.quantity; $dayCount++ }
    }
    $port = [ordered]@{
        holdings = $rows.Count; valuedHoldings = $valued.Count; totalValue = $(if ($valued.Count) { $total } else { $null })
        totalCost = $(if ($costCount -eq $valued.Count -and $costCount -gt 0) { $cost } else { $null })
        unrealized = $null; unrealizedPct = $null
        dayPnl = $(if ($dayCount -gt 0) { $dayPnl } else { $null }); dayPnlCoverage = $dayCount
        hhi = $hhi; effectiveN = $(if ($hhi) { 1 / $hhi } else { $null })
        topHolding = $(if ($top1) { $top1.ticker } else { $null }); topWeightPct = $(if ($top1) { $top1.weightPct } else { $null }); top3WeightPct = $top3
        weightsBasis = $(if ($valued.Count -eq $rows.Count) { 'all holdings' } else { "valued holdings only ($($valued.Count) of $($rows.Count)); others lack quantity or a verified price" })
    }
    if ($null -ne $port.totalCost -and $port.totalCost -gt 0) { $port.unrealized = $total - $port.totalCost; $port.unrealizedPct = $port.unrealized / $port.totalCost * 100 }
    # benchmarks
    $bm = [ordered]@{}
    $bmSrc = Get-UEIProp $Bundle 'benchmarks' ([ordered]@{})
    foreach ($b in @($bmSrc.Keys)) {
        $rec = $Bundle.benchmarks[$b]
        $lab = Get-UEIPriceLabel $rec $session
        $d = $null
        $bp = ConvertTo-UEINumber (Get-UEIProp $rec 'price'); $bprev = ConvertTo-UEINumber (Get-UEIProp $rec 'prevClose')
        if ($lab -ne 'STALE' -and $null -ne $bp -and $bprev) { $d = ($bp / $bprev - 1) * 100 }
        $bm[$b] = [ordered]@{ label = $lab; dailyPct = $d; periods = (Get-UEIPeriodReturns $rec $session) }
    }
    $sectorMap = Get-UEIProp $Config 'sectorBenchmarks' ([ordered]@{})
    foreach ($r in $rows) {
        $r.sectorBenchmark = $(if ($r.sector) { Get-UEIProp $sectorMap $r.sector } else { $null })
        $r.relative = [ordered]@{}
        foreach ($bk in @('SPY', $r.sectorBenchmark)) {
            if ($bk -and $bm.Contains($bk) -and $null -ne $r.periods['1M'] -and $null -ne $bm[$bk].periods['1M']) { $r.relative[$bk] = $r.periods['1M'] - $bm[$bk].periods['1M'] }
        }
    }
    return [ordered]@{ rows = $rows; portfolio = $port; benchmarks = $bm }
}

# ---------------------------------------------------------------- thesis scorecard
function Get-UEIVariance {
    <#
      Consistent variance convention:
        unit 'pct' (growth rates, margins, any percentage) -> percentage-point difference: actual - forecast
        any other unit (USD, USD/share, count)              -> percent difference: (actual - forecast) / |forecast| * 100
      performance = variance signed so that positive = better than forecast (respects higherIsBetter).
    #>
    param($Forecast, $Actual, [string]$Unit, $HigherIsBetter = $true)
    $f = ConvertTo-UEINumber $Forecast; $a = ConvertTo-UEINumber $Actual
    if ($null -eq $f -or $null -eq $a) { return $null }
    if ($Unit -eq 'pct') { $v = $a - $f; $u = 'pp' }
    else { if ($f -eq 0) { return $null }; $v = ($a - $f) / [math]::Abs($f) * 100; $u = '%' }
    $perf = $v; if (-not $HigherIsBetter) { $perf = -$v }
    return [ordered]@{ variance = $v; unit = $u; performance = $perf }
}

function Get-UEIThesisScorecard {
    param([string]$Ticker, $Entry, $Actuals, $Evidence, $Config)
    $tol = Get-UEIProp $Config 'thesisTolerances' ([ordered]@{ metTolerancePct = 2; majorMissPct = 10; metTolerancePP = 0.5; majorMissPP = 2 })
    $card = [ordered]@{ ticker = $Ticker; status = 'INSUFFICIENT DATA'; basis = 'none'; rows = @(); supporting = @(); challenging = @(); strengthen = @(); invalidate = @(); watch = @(); notes = @(); draft = $null; original = $null; integrityOk = $true }
    $ev = Get-UEIProp $Evidence $Ticker
    if ($ev) {
        $card.supporting = @(Get-UEIProp $ev 'supporting' @()); $card.challenging = @(Get-UEIProp $ev 'challenging' @())
        $card.strengthen = @(Get-UEIProp $ev 'wouldStrengthen' @()); $card.invalidate = @(Get-UEIProp $ev 'wouldInvalidate' @()); $card.watch = @(Get-UEIProp $ev 'watchNext' @())
    }
    if (-not $Entry -or -not $Entry.original) {
        $card.notes += 'No recipient thesis on file. A DRAFT research framework is shown for confirmation; it is not the recipient''s reasoning.'
        if ($Entry) { $card.draft = $Entry.draftFramework }
        return $card
    }
    $card.original = $Entry.original
    $card.integrityOk = Test-UEIThesisIntegrity $Entry
    if (-not $card.integrityOk) { $card.notes += 'WARNING: original thesis record failed its integrity check (edited after recording). Review thesis.json.' }
    $forecasts = Get-UEILatestForecasts $Entry
    $acts = @(Get-UEIProp $Actuals $Ticker @())
    $met = 0; $miss = 0; $major = 0; $scored = 0
    foreach ($f in $forecasts) {
        $actual = $null
        foreach ($a in $acts) { if ($a -and $a.metric -eq $f.metric -and $a.period -eq $f.period) { $actual = $a } }
        $hib = $true; if ($f.Contains('higherIsBetter')) { $hib = [bool]$f.higherIsBetter }
        $row = [ordered]@{ metric = $f.metric; period = $f.period; unit = (Get-UEIProp $f 'unit' ''); expected = $f.value; expectedSource = (Get-UEIProp $f 'source' 'recipient'); expectedDate = (Get-UEIProp $f 'sourceDate'); provenance = $f.provenance
            actual = $null; actualSource = $null; actualDate = $null; variance = $null; varianceUnit = $null; assessment = 'AWAITING ACTUAL' }
        if ($actual) {
            $row.actual = $actual.value; $row.actualSource = (Get-UEIProp $actual 'source'); $row.actualDate = (Get-UEIProp $actual 'date')
            $v = Get-UEIVariance $f.value $actual.value $row.unit $hib
            if ($v) {
                $row.variance = $v.variance; $row.varianceUnit = $v.unit; $scored++
                if ($v.unit -eq 'pp') { $okTol = $tol.metTolerancePP; $majTol = $tol.majorMissPP } else { $okTol = $tol.metTolerancePct; $majTol = $tol.majorMissPct }
                if ($v.performance -ge (-1 * $okTol)) { $row.assessment = 'MET'; $met++ }
                elseif ($v.performance -ge (-1 * $majTol)) { $row.assessment = 'MISSED'; $miss++ }
                else { $row.assessment = 'MAJOR MISS'; $major++ }
            }
        }
        $card.rows += , $row
    }
    # rule-based invalidation criteria supplied by the recipient
    $breaches = @()
    foreach ($c in @($Entry.original.invalidationCriteria)) {
        if (-not $c) { continue }
        foreach ($a in $acts) {
            if ($a -and $a.metric -eq $c.metric) {
                $av = ConvertTo-UEINumber $a.value; $cv = ConvertTo-UEINumber $c.value
                if (($c.operator -eq '<' -and $av -lt $cv) -or ($c.operator -eq '>' -and $av -gt $cv)) { $breaches += "$($c.metric) $($a.period) = $(Format-UEINum $av) breaches recipient criterion '$($c.metric) $($c.operator) $(Format-UEINum $cv)'" }
            }
        }
    }
    if ($breaches.Count) {
        $card.status = 'INVALIDATED'; $card.basis = 'recipient invalidation criteria'
        $card.notes += $breaches; $card.notes += 'Rule-based result: recipient should confirm before treating the thesis as broken.'
        return $card
    }
    if ($scored -gt 0) {
        $card.basis = "quantitative ($scored of $(@($forecasts).Count) forecasts scored)"
        if ($major -gt 0 -and ($major + $miss) * 2 -ge $scored) { $card.status = 'UNDER PRESSURE' }
        elseif ($major -gt 0 -or $miss -gt 0) { $card.status = 'MIXED' }
        else { $card.status = 'ON TRACK' }
        return $card
    }
    # No scoreable forecasts: accept a qualitative assessment only if it is explicitly evidenced
    $qual = Get-UEIProp $ev 'qualitativeStatus'
    if ($qual -and @('ON TRACK', 'MIXED', 'UNDER PRESSURE') -contains $qual -and ($card.supporting.Count + $card.challenging.Count) -gt 0) {
        $card.status = $qual; $card.basis = 'qualitative (no numeric forecasts supplied) [INTERPRETATION]'
    } else {
        $card.notes += 'Thesis has no numeric forecasts to test (incomplete). Ask the recipient for dated forecasts to enable a quantitative scorecard.'
    }
    return $card
}

function New-UEIDraftFramework {
    param([string]$Ticker, [string]$Name, [string]$Sector)
    $generic = @('What must revenue growth and operating margin be over the holding horizon for the current price to be justified?',
        'Which competitive advantage is the position relying on, and what evidence would show it eroding?',
        'What is the balance-sheet and free-cash-flow capacity to fund investment and buybacks?')
    $metrics = @('Revenue growth YoY', 'Operating margin', 'Diluted EPS (GAAP and adjusted)', 'Free cash flow', 'Forward guidance vs consensus')
    switch -Wildcard ([string]$Sector) {
        'Information Technology' { $generic += 'Is AI/data-center or cloud demand converting into durable revenue, or is it pulled forward?'; $metrics += @('Data-center / cloud segment revenue', 'Gross margin', 'Capex intensity of key customers') }
        'Communication Services' { $generic += 'Are advertising pricing, engagement and AI capex producing returns above the cost of capital?'; $metrics += @('Ad revenue growth', 'Capex as % of revenue', 'Regulatory/antitrust actions') }
        'Consumer Discretionary' { $generic += 'Is growth driven by volume, price, or mix, and how sensitive is it to consumer spending?'; $metrics += @('Segment operating income', 'Unit growth', 'Inventory levels') }
        'Financials' { $metrics += @('Net interest margin', 'Credit losses', 'CET1 ratio') }
        'Health Care' { $metrics += @('Pipeline milestones', 'Pricing/reimbursement changes', 'Patent expiries') }
        'Energy' { $metrics += @('Realized commodity prices', 'Production volumes', 'Breakeven cost') }
    }
    return [ordered]@{
        label = 'DRAFT - suggested research framework for recipient confirmation. This is NOT the recipient''s original thesis.'
        ticker = $Ticker; company = $Name; sector = $Sector; createdAt = (Get-Date).ToUniversalTime().ToString('o')
        questionsToAnswer = $generic; keyMetrics = $metrics
        possibleInvalidators = @('Sustained revenue growth below the rate implied by valuation', 'Structural margin compression', 'Loss of a key competitive position or adverse regulatory ruling')
        requestFromRecipient = @('Why was the position bought?', 'Dated forecasts (revenue, margin, EPS) with periods', 'Target price and horizon', 'Primary risks and expected catalysts', 'What would make you sell (invalidation criteria)')
    }
}

# ---------------------------------------------------------------- earnings & valuation
function Get-UEIEarningsSurprise {
    param($Actual, $Consensus)
    $a = ConvertTo-UEINumber $Actual; $c = ConvertTo-UEINumber $Consensus
    if ($null -eq $a) { return [ordered]@{ available = $false; note = 'Reported figure unavailable.' } }
    if ($null -eq $c) { return [ordered]@{ available = $false; actual = $a; note = 'Consensus not verified - surprise not calculated.' } }
    $res = [ordered]@{ available = $true; actual = $a; consensus = $c; surprise = $a - $c; surprisePct = $null }
    if ($c -ne 0) { $res.surprisePct = ($a - $c) / [math]::Abs($c) * 100 }
    return $res
}

function Get-UEIGrowth { param($Current, $Prior) $c = ConvertTo-UEINumber $Current; $p = ConvertTo-UEINumber $Prior; if ($null -eq $c -or $null -eq $p -or $p -eq 0) { return $null }; return ($c / $p - 1) * 100 }

function Merge-UEIEarningsCalendar {
    param($Store, $Events)
    foreach ($e in @($Events)) {
        if (-not $e) { continue }
        $found = $null
        foreach ($x in @($Store.events)) { if ($x.ticker -eq $e.ticker -and $x.fiscalPeriod -eq $e.fiscalPeriod) { $found = $x } }
        if ($found) { foreach ($k in @($e.Keys)) { if ($null -ne $e[$k]) { $found[$k] = $e[$k] } } }
        else { $n = ConvertTo-UEIHash $e; if (-not $n.Contains('analyzed')) { $n.analyzed = $false }; $Store.events = @($Store.events) + $n }
    }
    return $Store
}

function Get-UEIEarningsForSession {
    param($Store, [datetime]$SessionDate)
    return , @(@($Store.events) | Where-Object { $_ -and (ConvertTo-UEIDate $_.date) -eq $SessionDate.Date })
}

function Get-UEIValuationGrid {
    # Implied price = EPS x P/E across EPS and multiple shifts. A SCENARIO tool, not a forecast.
    param([double]$Eps, [double]$CenterMultiple, $Price, [double[]]$EpsShifts = @(-0.10, 0, 0.10), [double[]]$MultipleShifts = @(-0.20, 0, 0.20))
    $mults = @($MultipleShifts | ForEach-Object { $CenterMultiple * (1 + $_) })
    $rows = @()
    foreach ($es in $EpsShifts) {
        $e = $Eps * (1 + $es)
        $cells = @()
        foreach ($m in $mults) {
            $implied = $e * $m
            $vs = $null; $p = ConvertTo-UEINumber $Price
            if ($p) { $vs = ($implied / $p - 1) * 100 }
            $cells += , ([ordered]@{ multiple = $m; implied = $implied; vsPricePct = $vs })
        }
        $rows += , ([ordered]@{ eps = $e; epsShift = $es; cells = $cells })
    }
    return [ordered]@{ multiples = $mults; rows = $rows }
}

Export-ModuleMember -Function *-UEI*
