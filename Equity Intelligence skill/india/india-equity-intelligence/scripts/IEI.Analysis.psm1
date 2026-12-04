# IEI.Analysis.psm1 - metrics, thesis scorecard, earnings math, valuation sensitivities
Import-Module (Join-Path $PSScriptRoot 'IEI.Core.psm1') -DisableNameChecking

$script:Inv = [System.Globalization.CultureInfo]::InvariantCulture

# ---------------------------------------------------------------- price freshness & period returns
function Get-IEIPriceLabel {
    <#
      Classifies a price record from the research bundle.
      session: regular-close | after-hours | pre-market | delayed-intraday | intraday
    #>
    param($PriceRec, [datetime]$SessionDate)
    if (-not $PriceRec -or $null -eq (ConvertTo-IEINumber (Get-IEIProp $PriceRec 'price'))) { return 'UNAVAILABLE' }
    $asOf = ConvertTo-IEIDate (Get-IEIProp $PriceRec 'asOf')
    if (-not $asOf) { return 'UNAVAILABLE' }
    if ($asOf -lt $SessionDate.Date) { return 'STALE' }
    switch ([string](Get-IEIProp $PriceRec 'session' '')) {
        'regular-close' { if (Get-IEIProp $PriceRec 'verified' $false) { return 'VERIFIED CLOSE' } else { return 'CLOSE (single source)' } }
        'after-hours' { return 'AFTER-HOURS' }
        'pre-market' { return 'PRE-MARKET' }
        'delayed-intraday' { return 'DELAYED INTRADAY' }
        default { return 'UNLABELLED - treat as unverified' }
    }
}

function Get-IEICloseOnOrBefore {
    param($History, [datetime]$Date)
    $best = $null
    foreach ($h in @($History)) {
        if (-not $h) { continue }
        $d = ConvertTo-IEIDate $h.date
        if ($d -and $d -le $Date -and ($null -eq $best -or $d -gt $best.d)) { $best = @{ d = $d; close = (ConvertTo-IEINumber $h.close) } }
    }
    return $best
}

function Get-IEIPeriodReturns {
    # Uses split-adjusted closes from the bundle's history. Returns $null for any window the data cannot support.
    param($PriceRec, [datetime]$SessionDate)
    $res = [ordered]@{ '1W' = $null; '1M' = $null; '3M' = $null; 'YTD' = $null }
    $price = ConvertTo-IEINumber (Get-IEIProp $PriceRec 'price')
    $hist = @(Get-IEIProp $PriceRec 'history' @())
    if ($null -eq $price -or $hist.Count -eq 0) { return $res }
    $earliest = $null
    foreach ($h in $hist) { $d = ConvertTo-IEIDate $h.date; if ($d -and ($null -eq $earliest -or $d -lt $earliest)) { $earliest = $d } }
    $targets = [ordered]@{ '1W' = $SessionDate.AddDays(-7); '1M' = $SessionDate.AddMonths(-1); '3M' = $SessionDate.AddMonths(-3); 'YTD' = (New-Object DateTime $SessionDate.Year, 1, 1).AddDays(-1) }
    foreach ($k in $targets.Keys) {
        $t = $targets[$k]
        if ($t -lt $earliest) { continue }   # not enough history: never extrapolate
        $b = Get-IEICloseOnOrBefore $hist $t
        if ($b -and $b.close) { $res[$k] = ($price / $b.close - 1) * 100 }
    }
    return $res
}

# ---------------------------------------------------------------- portfolio metrics
function Get-IEIPortfolioMetrics {
    param($Positions, $Register, $Bundle, $Config)
    $session = ConvertTo-IEIDate $Bundle.sessionDate
    $rows = @()
    foreach ($tk in @($Positions.Keys)) {
        $p = $Positions[$tk]
        if ($p.closed) { continue }
        $sec = Get-IEIProp $Register.securities $tk
        $pr = Get-IEIProp $Bundle.prices $tk
        $label = Get-IEIPriceLabel $pr $session
        $price = $null; $prev = $null
        if ($label -ne 'UNAVAILABLE') { $price = ConvertTo-IEINumber $pr.price; $prev = ConvertTo-IEINumber (Get-IEIProp $pr 'prevClose') }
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
        $ah = Get-IEIProp $pr 'afterHours'
        $rows += , ([ordered]@{
                ticker = $tk; name = (Get-IEIProp $sec 'name' $tk); sector = (Get-IEIProp $sec 'sector')
                quantity = $p.quantity; avgCost = $p.avgCost; costBasis = $p.costBasis; purchaseDate = $p.purchaseDate
                price = $price; priceAsOf = (Get-IEIProp $pr 'asOf'); priceLabel = $label; priceSource = (Get-IEIProp $pr 'source')
                afterHours = $ah; dailyChange = $daily; dailyPct = $dailyPct
                periods = (Get-IEIPeriodReturns $pr $session)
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
    $bmSrc = Get-IEIProp $Bundle 'benchmarks' ([ordered]@{})
    foreach ($b in @($bmSrc.Keys)) {
        $rec = $Bundle.benchmarks[$b]
        $lab = Get-IEIPriceLabel $rec $session
        $d = $null
        $bp = ConvertTo-IEINumber (Get-IEIProp $rec 'price'); $bprev = ConvertTo-IEINumber (Get-IEIProp $rec 'prevClose')
        if ($lab -ne 'STALE' -and $null -ne $bp -and $bprev) { $d = ($bp / $bprev - 1) * 100 }
        $bm[$b] = [ordered]@{ label = $lab; dailyPct = $d; periods = (Get-IEIPeriodReturns $rec $session) }
    }
    $sectorMap = Get-IEIProp $Config 'sectorBenchmarks' ([ordered]@{})
    foreach ($r in $rows) {
        $r.sectorBenchmark = $(if ($r.sector) { Get-IEIProp $sectorMap $r.sector } else { $null })
        $r.relative = [ordered]@{}
        $broad = @(Get-IEIProp $Config 'broadBenchmarks' @('^NSEI'))[0]
        $r.broadBenchmark = $broad
        foreach ($bk in @($broad, $r.sectorBenchmark)) {
            if ($bk -and $bm.Contains($bk) -and $null -ne $r.periods['1M'] -and $null -ne $bm[$bk].periods['1M']) { $r.relative[$bk] = $r.periods['1M'] - $bm[$bk].periods['1M'] }
        }
    }
    return [ordered]@{ rows = $rows; portfolio = $port; benchmarks = $bm }
}

# ---------------------------------------------------------------- thesis scorecard
function Get-IEIVariance {
    <#
      Consistent variance convention:
        unit 'pct' (growth rates, margins, any percentage) -> percentage-point difference: actual - forecast
        any other unit (INR, INRcr, INR/share, units)       -> percent difference: (actual - forecast) / |forecast| * 100
      performance = variance signed so that positive = better than forecast (respects higherIsBetter).
    #>
    param($Forecast, $Actual, [string]$Unit, $HigherIsBetter = $true)
    $f = ConvertTo-IEINumber $Forecast; $a = ConvertTo-IEINumber $Actual
    if ($null -eq $f -or $null -eq $a) { return $null }
    if ($Unit -eq 'pct') { $v = $a - $f; $u = 'pp' }
    else { if ($f -eq 0) { return $null }; $v = ($a - $f) / [math]::Abs($f) * 100; $u = '%' }
    $perf = $v; if (-not $HigherIsBetter) { $perf = -$v }
    return [ordered]@{ variance = $v; unit = $u; performance = $perf }
}

function Get-IEIThesisScorecard {
    param([string]$Ticker, $Entry, $Actuals, $Evidence, $Config)
    $tol = Get-IEIProp $Config 'thesisTolerances' ([ordered]@{ metTolerancePct = 2; majorMissPct = 10; metTolerancePP = 0.5; majorMissPP = 2 })
    $card = [ordered]@{ ticker = $Ticker; status = 'INSUFFICIENT DATA'; basis = 'none'; rows = @(); supporting = @(); challenging = @(); strengthen = @(); invalidate = @(); watch = @(); notes = @(); draft = $null; original = $null; integrityOk = $true }
    $ev = Get-IEIProp $Evidence $Ticker
    if ($ev) {
        $card.supporting = @(Get-IEIProp $ev 'supporting' @()); $card.challenging = @(Get-IEIProp $ev 'challenging' @())
        $card.strengthen = @(Get-IEIProp $ev 'wouldStrengthen' @()); $card.invalidate = @(Get-IEIProp $ev 'wouldInvalidate' @()); $card.watch = @(Get-IEIProp $ev 'watchNext' @())
    }
    if (-not $Entry -or -not $Entry.original) {
        $card.notes += 'No recipient thesis on file. A DRAFT research framework is shown for confirmation; it is not the recipient''s reasoning.'
        if ($Entry) { $card.draft = $Entry.draftFramework }
        return $card
    }
    $card.original = $Entry.original
    $card.integrityOk = Test-IEIThesisIntegrity $Entry
    if (-not $card.integrityOk) { $card.notes += 'WARNING: original thesis record failed its integrity check (edited after recording). Review thesis.json.' }
    $forecasts = Get-IEILatestForecasts $Entry
    $acts = @(Get-IEIProp $Actuals $Ticker @())
    $met = 0; $miss = 0; $major = 0; $scored = 0
    foreach ($f in $forecasts) {
        $actual = $null
        foreach ($a in $acts) { if ($a -and $a.metric -eq $f.metric -and $a.period -eq $f.period) { $actual = $a } }
        $hib = $true; if ($f.Contains('higherIsBetter')) { $hib = [bool]$f.higherIsBetter }
        $row = [ordered]@{ metric = $f.metric; period = $f.period; unit = (Get-IEIProp $f 'unit' ''); expected = $f.value; expectedSource = (Get-IEIProp $f 'source' 'recipient'); expectedDate = (Get-IEIProp $f 'sourceDate'); provenance = $f.provenance
            actual = $null; actualSource = $null; actualDate = $null; variance = $null; varianceUnit = $null; assessment = 'AWAITING ACTUAL' }
        if ($actual) {
            $row.actual = $actual.value; $row.actualSource = (Get-IEIProp $actual 'source'); $row.actualDate = (Get-IEIProp $actual 'date')
            $v = Get-IEIVariance $f.value $actual.value $row.unit $hib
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
                $av = ConvertTo-IEINumber $a.value; $cv = ConvertTo-IEINumber $c.value
                if (($c.operator -eq '<' -and $av -lt $cv) -or ($c.operator -eq '>' -and $av -gt $cv)) { $breaches += "$($c.metric) $($a.period) = $(Format-IEINum $av) breaches recipient criterion '$($c.metric) $($c.operator) $(Format-IEINum $cv)'" }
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
    $qual = Get-IEIProp $ev 'qualitativeStatus'
    if ($qual -and @('ON TRACK', 'MIXED', 'UNDER PRESSURE') -contains $qual -and ($card.supporting.Count + $card.challenging.Count) -gt 0) {
        $card.status = $qual; $card.basis = 'qualitative (no numeric forecasts supplied) [INTERPRETATION]'
    } else {
        $card.notes += 'Thesis has no numeric forecasts to test (incomplete). Ask the recipient for dated forecasts to enable a quantitative scorecard.'
    }
    return $card
}

function New-IEIDraftFramework {
    param([string]$Ticker, [string]$Name, [string]$Sector)
    $generic = @('What must revenue growth and EBITDA margin be over the holding horizon for the current price (P/E, EV/EBITDA) to be justified?',
        'Which competitive advantage is the position relying on, and what evidence would show it eroding?',
        'How strong are the balance sheet, cash conversion and promoter/governance record?')
    $metrics = @('Revenue growth YoY', 'EBITDA margin', 'PAT and EPS growth', 'Free cash flow / cash conversion', 'Management guidance and commentary')
    switch -Wildcard ([string]$Sector) {
        'Banking' { $generic += 'Can loan growth stay ahead of deposit growth without squeezing margins or credit quality?'; $metrics = @('Advances (loan) growth YoY', 'Deposit growth and CASA ratio', 'Net interest margin (NIM)', 'Gross / net NPA ratio', 'Credit cost and slippages', 'ROA / ROE', 'CET1 / capital adequacy') }
        'Financial Services' { $metrics += @('AUM growth', 'Credit cost', 'Cost of funds') }
        'FMCG' { $generic += 'Is growth coming from volume or price, and how exposed is it to rural demand, monsoon and input costs?'; $metrics += @('Volume growth', 'Gross margin vs raw-material costs', 'Rural vs urban demand', 'Distribution reach') }
        'Automobile' { $generic += 'How do volumes, mix (SUVs/EVs/tractors) and commodity costs drive margins through the cycle?'; $metrics += @('Monthly volumes by segment', 'Market share', 'EBITDA per vehicle', 'Tractor volumes vs monsoon') }
        'Power' { $generic += 'How fast can the regulated asset base (capitalisation) grow, and are regulated returns stable?'; $metrics = @('Capex and capitalisation', 'Regulated equity / RoE', 'Transmission project wins (TBCB)', 'Collection efficiency', 'Dividend payout') }
        'Pharma' { $metrics += @('US generics pricing', 'USFDA inspection outcomes', 'Domestic formulations growth') }
        'IT' { $metrics += @('Constant-currency revenue growth', 'Deal wins (TCV)', 'Attrition and utilisation') }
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
function Get-IEIEarningsSurprise {
    param($Actual, $Consensus)
    $a = ConvertTo-IEINumber $Actual; $c = ConvertTo-IEINumber $Consensus
    if ($null -eq $a) { return [ordered]@{ available = $false; note = 'Reported figure unavailable.' } }
    if ($null -eq $c) { return [ordered]@{ available = $false; actual = $a; note = 'Consensus not verified - surprise not calculated.' } }
    $res = [ordered]@{ available = $true; actual = $a; consensus = $c; surprise = $a - $c; surprisePct = $null }
    if ($c -ne 0) { $res.surprisePct = ($a - $c) / [math]::Abs($c) * 100 }
    return $res
}

function Get-IEIGrowth { param($Current, $Prior) $c = ConvertTo-IEINumber $Current; $p = ConvertTo-IEINumber $Prior; if ($null -eq $c -or $null -eq $p -or $p -eq 0) { return $null }; return ($c / $p - 1) * 100 }

function Merge-IEIEarningsCalendar {
    param($Store, $Events)
    foreach ($e in @($Events)) {
        if (-not $e) { continue }
        $found = $null
        foreach ($x in @($Store.events)) { if ($x.ticker -eq $e.ticker -and $x.fiscalPeriod -eq $e.fiscalPeriod) { $found = $x } }
        if ($found) { foreach ($k in @($e.Keys)) { if ($null -ne $e[$k]) { $found[$k] = $e[$k] } } }
        else { $n = ConvertTo-IEIHash $e; if (-not $n.Contains('analyzed')) { $n.analyzed = $false }; $Store.events = @($Store.events) + $n }
    }
    return $Store
}

function Get-IEIEarningsForSession {
    param($Store, [datetime]$SessionDate)
    return , @(@($Store.events) | Where-Object { $_ -and (ConvertTo-IEIDate $_.date) -eq $SessionDate.Date })
}

function Get-IEIValuationGrid {
    # Implied price = EPS x P/E across EPS and multiple shifts. A SCENARIO tool, not a forecast.
    param([double]$Eps, [double]$CenterMultiple, $Price, [double[]]$EpsShifts = @(-0.10, 0, 0.10), [double[]]$MultipleShifts = @(-0.20, 0, 0.20))
    $mults = @($MultipleShifts | ForEach-Object { $CenterMultiple * (1 + $_) })
    $rows = @()
    foreach ($es in $EpsShifts) {
        $e = $Eps * (1 + $es)
        $cells = @()
        foreach ($m in $mults) {
            $implied = $e * $m
            $vs = $null; $p = ConvertTo-IEINumber $Price
            if ($p) { $vs = ($implied / $p - 1) * 100 }
            $cells += , ([ordered]@{ multiple = $m; implied = $implied; vsPricePct = $vs })
        }
        $rows += , ([ordered]@{ eps = $e; epsShift = $es; cells = $cells })
    }
    return [ordered]@{ multiples = $mults; rows = $rows }
}

Export-ModuleMember -Function *-IEI*
