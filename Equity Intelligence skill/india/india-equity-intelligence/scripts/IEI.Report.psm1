# IEI.Report.psm1 - daily pipeline (bundle -> metrics -> scorecards -> report) and persistence
Import-Module (Join-Path $PSScriptRoot 'IEI.Core.psm1') -DisableNameChecking
Import-Module (Join-Path $PSScriptRoot 'IEI.Analysis.psm1') -DisableNameChecking

$script:Inv = [System.Globalization.CultureInfo]::InvariantCulture
$script:ImpactScore = @{ high = 3; medium = 2; low = 1 }

function ConvertTo-IEICell { param($Text) if ($null -eq $Text) { return '' } return (([string]$Text) -replace '\|', '\|' -replace "`r?`n", ' ') }

function Format-IEISources {
    param($Sources)
    $parts = @()
    foreach ($s in @($Sources)) {
        if (-not $s) { continue }
        $t = Get-IEIProp $s 'title' (Get-IEIProp $s 'url' 'source')
        $u = Get-IEIProp $s 'url'
        $d = Get-IEIProp $s 'date'
        $x = $(if ($u) { "[$t]($u)" } else { "$t (no link)" })
        if ($d) { $x += " ($d)" }
        $parts += $x
    }
    if ($parts.Count -eq 0) { return '_no source supplied - treat as UNVERIFIED_' }
    return ($parts -join '; ')
}

function Add-IEIDevelopmentLines {
    param($L, $Dev, [string]$Prefix = '- ')
    $L.Add("$Prefix**$($Dev.ticker) - $($Dev.headline)** (category: $(Get-IEIProp $Dev 'category' 'n/a'); impact: $(Get-IEIProp $Dev 'impact' 'n/a'))")
    $ind = '    '
    if (Get-IEIProp $Dev 'context') { $L.Add("$ind- [CONTEXT] $($Dev.context)") }
    if (Get-IEIProp $Dev 'fact') { $L.Add("$ind- [FACT] $($Dev.fact)") }
    if (Get-IEIProp $Dev 'marketReaction') { $L.Add("$ind- [MARKET REACTION] $($Dev.marketReaction)") }
    if (Get-IEIProp $Dev 'mechanism') { $L.Add("$ind- [INTERPRETATION - causal mechanism] $($Dev.mechanism)") }
    if (Get-IEIProp $Dev 'interpretation') { $L.Add("$ind- [INTERPRETATION] $($Dev.interpretation)") }
    if (Get-IEIProp $Dev 'view') { $L.Add("$ind- [VIEW - interpretation] $($Dev.view)") }
    if (Get-IEIProp $Dev 'against') { $L.Add("$ind- [OTHER SIDE] $($Dev.against)") }
    if (Get-IEIProp $Dev 'uncertainty') { $L.Add("$ind- [UNCERTAIN] $($Dev.uncertainty)") }
    $L.Add("$ind- Sources: $(Format-IEISources (Get-IEIProp $Dev 'sources' @()))")
}

function Format-IEIPriceCell {
    param($Row)
    if ($null -eq $Row.price) { return 'unavailable' }
    $d = Format-IEIDate (ConvertTo-IEIDate $Row.priceAsOf)
    return "$(Format-IEIMoney $Row.price) ($($Row.priceLabel), $d)"
}

function Get-IEITopDevelopments {
    param($Bundle, $MetricsRows, [int]$Count = 5)
    $w = @{}; foreach ($r in $MetricsRows) { $w[$r.ticker] = $(if ($null -ne $r.weightPct) { $r.weightPct } else { 0 }) }
    $items = @()
    foreach ($d in @(Get-IEIProp $Bundle 'developments' @())) {
        if (-not $d) { continue }
        $s = $script:ImpactScore[[string](Get-IEIProp $d 'impact' 'low')]; if (-not $s) { $s = 1 }
        $score = $s * (1 + ($w[$d.ticker] / 100))
        if ((Get-IEIProp $d 'category') -eq 'earnings') { $score += 0.5 }
        $items += , @{ score = $score; kind = 'company'; item = $d }
    }
    foreach ($m in @(Get-IEIProp $Bundle 'macro' @())) {
        if (-not $m) { continue }
        $s = $script:ImpactScore[[string](Get-IEIProp $m 'impact' 'low')]; if (-not $s) { $s = 1 }
        $items += , @{ score = $s * 1.2; kind = 'macro'; item = $m }
    }
    return , @($items | Sort-Object { $_.score } -Descending | Select-Object -First $Count)
}

function New-IEIReportMarkdown {
    param($Ctx)
    $b = $Ctx.bundle; $m = $Ctx.metrics; $cfg = $Ctx.config
    $session = ConvertTo-IEIDate $b.sessionDate
    $L = New-Object 'System.Collections.Generic.List[string]'
    $rows = @($m.rows | Sort-Object @{ Expression = { if ($null -ne $_.weightPct) { $_.weightPct } else { -1 } }; Descending = $true }, @{ Expression = { $_.ticker } })
    $cards = $Ctx.scorecards

    $bnames = Get-IEIProp $cfg 'benchmarkNames' @{}
    $bn = { param($k) $n = Get-IEIProp $bnames $k; if ($n) { $n } else { $k } }
    $L.Add("# INDIA PORTFOLIO DAILY INTELLIGENCE $([char]0x2014) $(Format-IEIDate $session)")
    $L.Add('')
    $hdr = "Generated $($Ctx.generatedEt) | Session: $(Format-IEIDate $session) NSE regular session (close 15:30 IST)"
    if ($Ctx.decision -and $Ctx.decision.earlyClose) { $hdr += " ($($Ctx.decision.earlyClose))" }
    if ($Ctx.decision -and $Ctx.decision.catchUp) { $hdr += ' | CATCH-UP REPORT (scheduled run was missed)' }
    if ($Ctx.decision -and $Ctx.decision.warning) { $hdr += " | WARNING: $($Ctx.decision.warning)" }
    $L.Add("_$hdr. Labels: [CONTEXT] background, [FACT] verified/sourced, [MARKET REACTION] observed price/volume response, [INTERPRETATION] analyst inference, [VIEW] stated stance with reasoning, [FORECAST] forward-looking estimate, [SCENARIO] hypothetical, [UNCERTAIN] unresolved or single-source, [DRAFT] needs recipient confirmation. Research support only - not SEBI-registered investment advice; no orders are placed._")
    $L.Add('')

    # A
    $L.Add('## A. PORTFOLIO SNAPSHOT'); $L.Add('')
    $L.Add('| Ticker | Last verified price | Daily change | Return since purchase | Weight | Thesis status |')
    $L.Add('|---|---|---|---|---|---|')
    foreach ($r in $rows) {
        $dc = 'n/a'
        if ($r.priceLabel -eq 'STALE') { $dc = 'n/a (price stale)' }
        elseif ($null -ne $r.dailyChange) { $dc = "$(Format-IEIMoney $r.dailyChange -Signed) ($(Format-IEIPct $r.dailyPct))" }
        $ret = 'n/a - cost basis not supplied'
        if ($null -ne $r.returnSincePurchasePct) {
            $ret = Format-IEIPct $r.returnSincePurchasePct
            if ($null -ne $r.unrealized) { $ret += " ($(Format-IEIMoney $r.unrealized -Signed))" }
            if ($null -ne $r.totalReturnPct -and [math]::Abs($r.totalReturnPct - $r.returnSincePurchasePct) -gt 0.005) { $ret += "; incl. verified dividends $(Format-IEIPct $r.totalReturnPct)" }
        } elseif ($null -eq $r.price) { $ret = 'n/a - no verified price' }
        $wt = 'n/a'
        if ($null -ne $r.weightPct) { $wt = Format-IEIPct $r.weightPct -Unsigned }
        elseif ($null -ne $r.suppliedWeightPct) { $wt = "$(Format-IEIPct $r.suppliedWeightPct -Unsigned) (recipient-supplied)" }
        $st = $cards[$r.ticker].status
        if ($cards[$r.ticker].basis -like 'qualitative*') { $st += ' (qualitative)' }
        $L.Add("| $($r.ticker) | $(Format-IEIPriceCell $r) | $dc | $ret | $wt | $st |")
    }
    $L.Add('')
    $p = $m.portfolio
    $L.Add("- Portfolio value: $(Format-IEIMoney $p.totalValue) ($($p.weightsBasis)).")
    if ($null -ne $p.unrealized) { $L.Add("- Cost basis $(Format-IEIMoney $p.totalCost); unrealized P/L $(Format-IEIMoney $p.unrealized -Signed) ($(Format-IEIPct $p.unrealizedPct)).") }
    else { $L.Add('- Unrealized P/L for the whole portfolio: unavailable (cost basis missing for at least one valued holding).') }
    if ($null -ne $p.dayPnl) { $L.Add("- Today's P/L on holdings with fresh prices: $(Format-IEIMoney $p.dayPnl -Signed) ($($p.dayPnlCoverage) holdings).") }
    if ($p.topHolding) { $L.Add("- Concentration: largest position $($p.topHolding) $(Format-IEIPct $p.topWeightPct -Unsigned); top-3 $(Format-IEIPct $p.top3WeightPct -Unsigned); HHI $(Format-IEINum $p.hhi 3) (effective number of positions $(Format-IEINum $p.effectiveN 1)).") }
    $L.Add('')
    $broadK = @(Get-IEIProp $cfg 'broadBenchmarks' @('^NSEI'))[0]
    $L.Add("| Ticker | 1W | 1M | 3M | YTD | 1M vs $(& $bn $broadK) | Sector index | 1M vs sector |")
    $L.Add('|---|---|---|---|---|---|---|---|')
    foreach ($r in $rows) {
        $se = $(if ($r.sectorBenchmark) { & $bn $r.sectorBenchmark } else { 'n/a' })
        $vsS = $(if ($r.relative.Contains($broadK)) { Format-IEIPct $r.relative[$broadK] } else { 'n/a' })
        $vsSec = $(if ($r.sectorBenchmark -and $r.relative.Contains($r.sectorBenchmark)) { Format-IEIPct $r.relative[$r.sectorBenchmark] } else { 'n/a' })
        $L.Add("| $($r.ticker) | $(Format-IEIPct $r.periods['1W']) | $(Format-IEIPct $r.periods['1M']) | $(Format-IEIPct $r.periods['3M']) | $(Format-IEIPct $r.periods['YTD']) | $vsS | $se | $vsSec |")
    }
    $L.Add('')
    if (@($m.benchmarks.Keys).Count) {
        $bl = @(); foreach ($k in $m.benchmarks.Keys) { $x = $m.benchmarks[$k]; $bl += "$(& $bn $k) $(Format-IEIPct $x.dailyPct) today, $(Format-IEIPct $x.periods['YTD']) YTD" }
        $L.Add("- Benchmarks: $($bl -join '; ').")
    }
    $L.Add('')

    # B
    $L.Add('## B. FIVE MOST IMPORTANT DEVELOPMENTS'); $L.Add('')
    $top = Get-IEITopDevelopments $b $rows 5
    if ($top.Count -eq 0) { $L.Add('_No material developments identified in today''s research window._') }
    $i = 1
    foreach ($t in $top) {
        if ($t.kind -eq 'company') { Add-IEIDevelopmentLines $L $t.item "$i. " }
        else {
            $mi = $t.item
            $L.Add("$i. **MACRO - $($mi.topic)** (impact: $(Get-IEIProp $mi 'impact' 'n/a'))")
            $L.Add("    - [FACT] $($mi.fact)")
            if (Get-IEIProp $mi 'interpretation') { $L.Add("    - [INTERPRETATION] $($mi.interpretation)") }
            $L.Add("    - Sources: $(Format-IEISources (Get-IEIProp $mi 'sources' @()))")
        }
        $i++
    }
    $L.Add('')

    # C
    $L.Add('## C. COMPANY-BY-COMPANY RESEARCH'); $L.Add('')
    foreach ($r in $rows) {
        $tk = $r.ticker
        $L.Add("### $tk - $($r.name)$(if ($r.sector) { " ($($r.sector))" })")
        $L.Add("- Price: $(Format-IEIPriceCell $r). Source: $(if ($r.priceSource) { $r.priceSource } else { 'none' }).")
        $pos = "- Position: quantity $(if ($null -ne $r.quantity) { [string]::Format($script:Inv, '{0:#,0.########}', [double]$r.quantity) } else { 'unavailable' }); avg cost $(Format-IEIMoney $r.avgCost); cost basis $(Format-IEIMoney $r.costBasis); market value $(Format-IEIMoney $r.marketValue); purchase date $(if ($r.purchaseDate) { $r.purchaseDate } else { 'unavailable' })."
        $L.Add($pos)
        if (@($r.splitsApplied).Count) { $L.Add("- Corporate actions applied to cost basis: $(@($r.splitsApplied) -join ', ') (quantity and average cost split-adjusted; total cost unchanged).") }
        if ($r.returnNote) { $L.Add("- Note: $($r.returnNote)") }
        $devs = @(@(Get-IEIProp $b 'developments' @()) | Where-Object { $_ -and $_.ticker -eq $tk })
        if ($devs.Count) { $L.Add('- Developments:'); foreach ($d in $devs) { Add-IEIDevelopmentLines $L $d '  - ' } }
        else { $L.Add('- Developments: no material company-specific items identified in today''s research window.') }
        $val = Get-IEIProp (Get-IEIProp $b 'valuation' @{}) $tk
        if ($val) {
            $vp = @(); foreach ($k in $val.Keys) { if ($k -notin @('source', 'sources', 'asOf')) { $vp += "$k $(if ($val[$k] -is [ValueType] -and -not ($val[$k] -is [bool])) { Format-IEINum $val[$k] } else { $val[$k] })" } }
            $L.Add("- Valuation [FACT unless labelled]: $($vp -join '; ') (as of $(Get-IEIProp $val 'asOf' 'n/a'); source: $(Get-IEIProp $val 'source' 'unverified')).")
            $fe = ConvertTo-IEINumber (Get-IEIProp $val 'forwardEps'); $fpe = ConvertTo-IEINumber (Get-IEIProp $val 'forwardPE')
            if ($fe -and $fpe -and $r.price) {
                $g = Get-IEIValuationGrid -Eps $fe -CenterMultiple $fpe -Price $r.price
                $L.Add("- [SCENARIO] Valuation sensitivity (implied price = forward EPS x P/E; EPS basis: $(Get-IEIProp $val 'forwardEpsBasis' 'unlabelled'); not a price target):")
                $L.Add('')
                $L.Add("  | EPS \ P/E | $(($g.multiples | ForEach-Object { Format-IEINum $_ 1 }) -join ' | ') |")
                $L.Add("  |---|$((@($g.multiples) | ForEach-Object { '---' }) -join '|')|")
                foreach ($gr in $g.rows) {
                    $cellsTxt = @($gr.cells | ForEach-Object { "$(Format-IEIMoney $_.implied) ($(Format-IEIPct $_.vsPricePct 0))" })
                    $L.Add("  | $(Format-IEIMoney $gr.eps) ($(Format-IEIPct ($gr.epsShift * 100) 0)) | $($cellsTxt -join ' | ') |")
                }
                $L.Add('')
            }
        }
        $dr = Get-IEIProp (Get-IEIProp $b 'decisionReview' @{}) $tk
        $chg = $Ctx.changes[$tk]
        $L.Add('- Decision review (research support, not an instruction):')
        $L.Add("  - What changed since the last analysis: $(if ($chg) { $chg } else { 'first evaluation on record.' })$(if (Get-IEIProp $dr 'changed') { ' Research: ' + $dr.changed })")
        $L.Add("  - Thesis stronger or weaker: $(Get-IEIProp $dr 'thesisDirection' 'not assessed') [INTERPRETATION]")
        $L.Add("  - Valuation reassessment needed: $(Get-IEIProp $dr 'valuation' 'not assessed') [INTERPRETATION]")
        $L.Add("  - Forecast assumptions still defensible: $(Get-IEIProp $dr 'assumptions' 'not assessed') [INTERPRETATION]")
        $L.Add("  - Analysis that could justify maintaining / reducing / increasing exposure: $(Get-IEIProp $dr 'furtherAnalysis' 'not assessed')")
        $L.Add("  - Upcoming events that could change the assessment: $(Get-IEIProp $dr 'upcomingEvents' 'see section H')")
        foreach ($sc in @(Get-IEIProp $dr 'scenarios' @())) {
            if (-not $sc) { continue }
            $L.Add("  - [SCENARIO] $($sc.name): $($sc.assumption)$(if ($null -ne (Get-IEIProp $sc 'impliedValue')) { ' -> implied value ' + (Format-IEIMoney (ConvertTo-IEINumber $sc.impliedValue)) })")
        }
        foreach ($rk in @(Get-IEIProp $dr 'risks' @())) { if ($rk) { $L.Add("  - Risk consideration: $rk") } }
        $L.Add('')
    }

    # D
    $L.Add('## D. FORECAST VERSUS ACTUAL SCORECARD'); $L.Add('')
    $L.Add('_Variance convention: percentages (growth, margins) in percentage points = actual - forecast; currency/per-share values in % = (actual - forecast) / |forecast|. Scores business results only; share-price performance never sets the status._')
    $L.Add('')
    foreach ($r in $rows) {
        $c = $cards[$r.ticker]
        $L.Add("### $($r.ticker): $($c.status)$(if ($c.basis -ne 'none') { " - basis: $($c.basis)" })")
        if ($c.original) {
            $o = $c.original
            $L.Add("- Original thesis (recorded $(Format-IEIDate (ConvertTo-IEIDate $o.recordedAt)), source date $(Get-IEIProp $o 'sourceDate' 'unavailable')): $(if ($o.statement) { '"' + $o.statement + '"' } else { 'statement not supplied' })")
            if (Get-IEIProp $o 'authorship') { $L.Add("- Authorship: $($o.authorship)") }
            if ($null -ne (Get-IEIProp $o 'targetPrice')) { $L.Add("- Recipient target price $(Format-IEIMoney (ConvertTo-IEINumber $o.targetPrice)), horizon $(Get-IEIProp $o 'horizon' 'unavailable') [FORECAST - recipient].") }
            $revs = @($Ctx.thesisStore.theses[$r.ticker].revisions | Where-Object { $_ })
            if ($revs.Count) { $L.Add("- Revisions on file: $($revs.Count) (latest $($revs[-1].sourceDate): $($revs[-1].reason)). Original preserved separately.") }
        }
        if (@($c.rows).Count) {
            $L.Add('')
            $L.Add('| Metric | Period | Original/latest expectation (source, date) | Latest actual (source) | Variance | Assessment |')
            $L.Add('|---|---|---|---|---|---|')
            foreach ($x in $c.rows) {
                $u = $(if ($x.unit -eq 'pct') { '%' } else { " $($x.unit)" })
                $exp = "$(Format-IEINum $x.expected)$u ($($x.provenance); $($x.expectedSource), $(if ($x.expectedDate) { $x.expectedDate } else { 'undated' }))"
                $act = $(if ($null -ne $x.actual) { "$(Format-IEINum $x.actual)$u ($(ConvertTo-IEICell $x.actualSource))" } else { 'not yet reported' })
                $var = $(if ($null -ne $x.variance) { "$(if ($x.variance -gt 0) { '+' })$(Format-IEINum $x.variance) $($x.varianceUnit)" } else { 'n/a' })
                $L.Add("| $($x.metric) | $($x.period) | $(ConvertTo-IEICell $exp) | $act | $var | $($x.assessment) |")
            }
            $L.Add('')
        }
        if ($null -ne $r.returnSincePurchasePct) { $L.Add("- Stock-price context (not used for status): $(Format-IEIPct $r.returnSincePurchasePct) since purchase.") }
        foreach ($s in $c.supporting) { $L.Add("- Evidence supporting: $s") }
        foreach ($s in $c.challenging) { $L.Add("- Evidence challenging: $s") }
        foreach ($s in $c.strengthen) { $L.Add("- Would strengthen: $s") }
        foreach ($s in $c.invalidate) { $L.Add("- Would invalidate: $s") }
        foreach ($s in $c.watch) { $L.Add("- Watch next: $s") }
        foreach ($s in $c.notes) { $L.Add("- Note: $s") }
        if ($c.draft) {
            $L.Add("- [DRAFT] $($c.draft.label)")
            $L.Add("  - Questions: $(@($c.draft.questionsToAnswer) -join ' / ')")
            $L.Add("  - Key metrics to track: $(@($c.draft.keyMetrics) -join ', ')")
            $L.Add("  - Requested from recipient: $(@($c.draft.requestFromRecipient) -join '; ')")
        }
        $L.Add('')
    }

    # E
    $L.Add('## E. EARNINGS CALENDAR AND EARNINGS REPORTS'); $L.Add('')
    $upcoming = @(@($Ctx.earningsStore.events) | Where-Object { $_ -and (ConvertTo-IEIDate $_.date) -ge $session } | Sort-Object { $_.date })
    if ($upcoming.Count) {
        $L.Add('| Ticker | Fiscal period | Date | Timing | Status | Source |'); $L.Add('|---|---|---|---|---|---|')
        foreach ($e in $upcoming) { $L.Add("| $($e.ticker) | $($e.fiscalPeriod) | $($e.date) | $(Get-IEIProp $e 'timing' 'n/a') | $(if (Get-IEIProp $e 'confirmed' $false) { 'CONFIRMED by company' } else { 'ESTIMATED - unconfirmed' }) | $(Format-IEISources @(Get-IEIProp $e 'source')) |") }
    } else { $L.Add('_No upcoming earnings dates on record. Research step must refresh dates from investor-relations pages._') }
    $L.Add('')
    $todayEv = Get-IEIEarningsForSession $Ctx.earningsStore $session
    $reports = @(Get-IEIProp $b 'earningsReports' @())
    foreach ($ev in $todayEv) {
        if (-not (@($reports | Where-Object { $_ -and $_.ticker -eq $ev.ticker }).Count)) { $L.Add("- $($ev.ticker) $($ev.fiscalPeriod) results scheduled today ($(Get-IEIProp $ev 'timing' 'timing n/a')) - not yet available or not verified at report time. Will be analysed in the next run.") }
    }
    foreach ($er in $reports) {
        if (-not $er) { continue }
        $L.Add("### Earnings: $($er.ticker) $($er.fiscalPeriod) (released $($er.releaseDate))")
        $L.Add("- Official documents: $(Format-IEISources (Get-IEIProp $er 'officialLinks' @()))")
        $L.Add('')
        $L.Add('| Metric | Reported | Consensus (source) | Surprise | YoY growth |'); $L.Add('|---|---|---|---|---|')
        # metrics: [{name, unit: INR | INR/share | pct, actual, consensus, consensusSource, priorYear}]
        foreach ($mm in @(Get-IEIProp $er 'metrics' @())) {
            if (-not $mm) { continue }
            $unit = [string](Get-IEIProp $mm 'unit' 'INR')
            $act = ConvertTo-IEINumber (Get-IEIProp $mm 'actual'); $cons = ConvertTo-IEINumber (Get-IEIProp $mm 'consensus'); $py = ConvertTo-IEINumber (Get-IEIProp $mm 'priorYear')
            $fmt = { param($v) if ($null -eq $v) { 'unavailable' } elseif ($unit -eq 'pct') { "$(Format-IEINum $v)%" } elseif ($unit -eq 'INR/share') { Format-IEIMoney $v } else { Format-IEICrore $v } }
            if ($unit -eq 'pct') {
                $surTxt = $(if ($null -ne $act -and $null -ne $cons) { "$(if ($act -ge $cons) { '+' })$(Format-IEINum ($act - $cons)) pp" } else { 'n/a' })
                $grTxt = $(if ($null -ne $act -and $null -ne $py) { "$(if ($act -ge $py) { '+' })$(Format-IEINum ($act - $py)) pp" } else { 'n/a' })
                $consTxt = $(if ($null -ne $cons) { "$(& $fmt $cons) ($(Get-IEIProp $mm 'consensusSource' 'source n/a'))" } else { 'not verified' })
            } else {
                $sur = Get-IEIEarningsSurprise $act $cons
                $consTxt = $(if ($sur.available) { "$(& $fmt $sur.consensus) ($(Get-IEIProp $mm 'consensusSource' 'source n/a'))" } else { 'not verified' })
                $surTxt = $(if ($sur.available) { Format-IEIPct $sur.surprisePct } else { 'n/a' })
                $grTxt = Format-IEIPct (Get-IEIGrowth $act $py)
            }
            $L.Add("| $(Get-IEIProp $mm 'name' 'metric') | $(& $fmt $act) | $consTxt | $surTxt | $grTxt |")
        }
        $L.Add('')
        foreach ($sec in @(@('segments', 'Operating and segment performance'), @('guidance', 'Guidance changes and management commentary'), @('cashFlowBalanceSheet', 'Cash flow, balance sheet and asset quality'), @('nonRecurring', 'Exceptional items and standalone vs consolidated'), @('thesisImplications', 'Investment thesis implications [INTERPRETATION]'), @('callTakeaways', 'Earnings-call takeaways (verified transcript content only)'), @('openQuestions', 'Questions that remain unanswered'))) {
            $vals = @(Get-IEIProp $er $sec[0] @())
            if ($vals.Count -eq 0) { $L.Add("- $($sec[1]): not available / not verified.") }
            else { $L.Add("- $($sec[1]):"); foreach ($v in $vals) { $L.Add("    - $v") } }
        }
        $L.Add('')
    }

    # F
    $L.Add('## F. MACRO DEVELOPMENTS AND PORTFOLIO EXPOSURES'); $L.Add('')
    $macro = @(Get-IEIProp $b 'macro' @() | Where-Object { $_ })
    if ($macro.Count -eq 0) { $L.Add('_No material macro developments identified today._') }
    foreach ($mi in $macro) {
        $L.Add("- **$($mi.topic)** - [FACT] $($mi.fact)")
        if (Get-IEIProp $mi 'interpretation') { $L.Add("    - [INTERPRETATION] $($mi.interpretation)") }
        foreach ($s in @(Get-IEIProp $mi 'sensitivity' @())) { if ($s) { $L.Add("    - Exposure - $($s.target) ($(Get-IEIProp $s 'direction' 'direction n/a')): $($s.why)") } }
        $L.Add("    - Sources: $(Format-IEISources (Get-IEIProp $mi 'sources' @()))")
    }
    $L.Add('')

    # G
    $L.Add('## G. THESIS CHANGES AND ISSUES TO REVIEW'); $L.Add('')
    $gItems = @()
    foreach ($a in $Ctx.alerts) { $gItems += "[ALERT] $($a.message)" }
    foreach ($r in $rows) {
        if (@($r.missingFields).Count) { $gItems += "$($r.ticker): missing $(@($r.missingFields) -join ', ') - metrics needing these are not calculated. Ask the recipient; do not estimate." }
        foreach ($n in @($r.notes)) { if ($n) { $gItems += "$($r.ticker): $n" } }
        if ($cards[$r.ticker].draft) { $gItems += "$($r.ticker): draft research framework awaiting recipient confirmation (no original thesis on file)." }
        $sec = Get-IEIProp $Ctx.register.securities $r.ticker
        if ($sec -and -not (Get-IEIProp $sec 'identityVerified' $false)) { $gItems += "$($r.ticker): listing/identity (name, ISIN, series) not yet verified from the NSE/BSE company page." }
        if ($sec -and @(Get-IEIProp $sec 'formerTickers' @()).Count) { $gItems += "$($r.ticker): formerly $(@($sec.formerTickers) -join ', ') - history and filings searched under both symbols." }
    }
    foreach ($g in @(Get-IEIProp $b 'issuesToReview' @())) { if ($g) { $gItems += $g } }
    if ($gItems.Count -eq 0) { $L.Add('_No thesis status changes or open issues._') } else { foreach ($g in $gItems) { $L.Add("- $g") } }
    $L.Add('')

    # H
    $L.Add('## H. UPCOMING CATALYSTS'); $L.Add('')
    $cats = @()
    foreach ($c in @(Get-IEIProp $b 'catalysts' @())) { if ($c) { $cats += , @{ date = $c.date; text = "$($c.ticker): $($c.event) $(if (Get-IEIProp $c 'confirmed' $false) { '(CONFIRMED)' } else { '(EXPECTED - unconfirmed)' })" } } }
    foreach ($e in $upcoming) { $cats += , @{ date = $e.date; text = "$($e.ticker): $($e.fiscalPeriod) earnings $(Get-IEIProp $e 'timing' '') $(if (Get-IEIProp $e 'confirmed' $false) { '(CONFIRMED)' } else { '(ESTIMATED)' })" } }
    $cats = @($cats | Sort-Object { $_.date })
    if ($cats.Count -eq 0) { $L.Add('_No catalysts on record._') } else { foreach ($c in $cats) { $L.Add("- $($c.date) - $($c.text)") } }
    $L.Add('')

    # I
    $L.Add('## I. DATA FRESHNESS AND SOURCE LINKS'); $L.Add('')
    $L.Add('| Instrument | Price | Label | As of | Source |'); $L.Add('|---|---|---|---|---|')
    foreach ($r in $rows) { $L.Add("| $($r.ticker) | $(Format-IEIMoney $r.price) | $($r.priceLabel) | $(if ($r.priceAsOf) { $r.priceAsOf } else { 'n/a' }) | $(ConvertTo-IEICell $(if ($r.priceSource) { $r.priceSource } else { 'none' })) |") }
    foreach ($k in $m.benchmarks.Keys) { $br = $b.benchmarks[$k]; $L.Add("| $(& $bn $k) (index) | $(Format-IEINum (ConvertTo-IEINumber (Get-IEIProp $br 'price'))) | $($m.benchmarks[$k].label) | $(Get-IEIProp $br 'asOf' 'n/a') | $(ConvertTo-IEICell (Get-IEIProp $br 'source' 'none')) |") }
    $L.Add('')
    foreach ($g in @(Get-IEIProp $b 'dataGaps' @())) { if ($g) { $L.Add("- Data gap: $g") } }
    $all = @{}
    foreach ($d in @(Get-IEIProp $b 'developments' @()) + @(Get-IEIProp $b 'macro' @())) { foreach ($s in @(Get-IEIProp $d 'sources' @())) { $u = Get-IEIProp $s 'url'; if ($u -and -not $all.ContainsKey($u)) { $all[$u] = $s } } }
    foreach ($er in $reports) { foreach ($s in @(Get-IEIProp $er 'officialLinks' @())) { $u = Get-IEIProp $s 'url'; if ($u -and -not $all.ContainsKey($u)) { $all[$u] = $s } } }
    if ($all.Count) { $L.Add(''); $L.Add('Sources consulted:'); foreach ($u in ($all.Keys | Sort-Object)) { $L.Add("- $(Format-IEISources @($all[$u]))") } }
    $L.Add('')
    $L.Add('_Prices in INR. VERIFIED CLOSE = NSE closing price (15:30 IST session) confirmed by two sources; CLOSE (single source) = one source; STALE = older than the session date (never shown as current); DELAYED INTRADAY quotes are labelled and never treated as the close. Quantities and cost basis come only from the recipient''s register; broker screenshots are not price sources. This report is research support, not SEBI-registered investment advice, and makes no claim about future returns._')
    return ($L -join "`n")
}

function New-IEIHolidayNotice {
    param([string]$DataDir, $Decision)
    $es = Read-IEIJson (Join-Path (Get-IEIDataDir $DataDir) 'earnings.json') ([ordered]@{ events = @() })
    $today = ConvertTo-IEIDate $Decision.sessionDate
    $L = New-Object 'System.Collections.Generic.List[string]'
    $L.Add("# INDIA PORTFOLIO DAILY INTELLIGENCE $([char]0x2014) $(Format-IEIDate $today)")
    $L.Add('')
    $L.Add("NSE and BSE are closed today: $($Decision.holiday). No new closing prices; no portfolio snapshot is produced. Next report due $($Decision.nextReportDue).")
    $up = @(@($es.events) | Where-Object { $_ -and (ConvertTo-IEIDate $_.date) -ge $today -and (ConvertTo-IEIDate $_.date) -le $today.AddDays(14) } | Sort-Object { $_.date })
    if ($up.Count) { $L.Add(''); $L.Add('Earnings in the next 14 days:'); foreach ($e in $up) { $L.Add("- $($e.date) $($e.ticker) $($e.fiscalPeriod) $(if (Get-IEIProp $e 'confirmed' $false) { '(confirmed)' } else { '(estimated)' })") } }
    return ($L -join "`n")
}

function Invoke-IEIDailyRun {
    param([string]$DataDir, [string]$BundlePath, $Decision, [datetime]$NowUtc = [datetime]::UtcNow)
    $dd = Initialize-IEIDataDir $DataDir
    $cfg = Get-IEIConfig $dd
    $bundle = Read-IEIJson $BundlePath $null
    if (-not $bundle -or -not $bundle.sessionDate) { throw "Bundle $BundlePath is missing or has no sessionDate." }
    $session = ConvertTo-IEIDate $bundle.sessionDate
    if (-not (Test-IEITradingDay $session $cfg)) { throw "Bundle sessionDate $($bundle.sessionDate) is not an NSE trading day (weekend, listed holiday, and not a special session)." }
    $reg = Get-IEIRegister $dd
    # verified corporate actions from research -> register (idempotent)
    $ca = Get-IEIProp $bundle 'corporateActions' ([ordered]@{})
    foreach ($tk in @($ca.Keys)) {
        foreach ($a in @($ca[$tk])) {
            if (-not $a) { continue }
            $src = Get-IEIProp $a 'source'
            if ($a.type -eq 'split') { if ($src) { Add-IEITransaction -Register $reg -Ticker $tk -Type SPLIT -Date $a.exDate -Ratio $a.ratio -Source $src -Verified $true | Out-Null } }
            elseif ($a.type -eq 'bonus') { if ($src) { Add-IEITransaction -Register $reg -Ticker $tk -Type BONUS -Date $a.exDate -Ratio $a.ratio -Source $src -Verified $true | Out-Null } }
            elseif ($a.type -eq 'demerger') { if ($src) { Add-IEITransaction -Register $reg -Ticker $tk -Type DEMERGER -Date $a.exDate -Ratio $a.ratio -NewTicker $a.newTicker -CostShare (Get-IEIProp $a 'costShare') -Source $src -Verified $true | Out-Null; if ($a.newTicker -and -not $reg.securities.Contains($a.newTicker)) { Add-IEISecurity -Register $reg -Ticker $a.newTicker -Name (Get-IEIProp $a 'newName') -Sector (Get-IEIProp $a 'newSector') | Out-Null } } }
            elseif ($a.type -eq 'merger') { if ($src) { Add-IEITransaction -Register $reg -Ticker $tk -Type RENAME -Date $a.exDate -Ratio $a.ratio -NewTicker $a.newTicker -Source $src -Verified $true | Out-Null; if ($a.newTicker -and -not $reg.securities.Contains($a.newTicker)) { Add-IEISecurity -Register $reg -Ticker $a.newTicker -RenamedFrom $tk | Out-Null } } }
            elseif ($a.type -eq 'dividend') { Add-IEITransaction -Register $reg -Ticker $tk -Type DIVIDEND -Date $a.exDate -AmountPerShare $a.amountPerShare -Source $(if ($src) { $src } else { 'unsourced' }) -Verified ([bool]$src) | Out-Null }
        }
    }
    foreach ($tk in @((Get-IEIProp $bundle 'identity' ([ordered]@{})).Keys)) {
        $idr = $bundle.identity[$tk]
        if ($reg.securities.Contains($tk)) {
            $s = $reg.securities[$tk]
            foreach ($k in @('name', 'exchange', 'cik', 'sector', 'currency')) { if (Get-IEIProp $idr $k) { $s[$k] = $idr[$k] } }
            if (Get-IEIProp $idr 'verified' $false) { $s.identityVerified = $true }
        }
    }
    Save-IEIRegister $reg $dd
    $positions = Get-IEIPositions $reg
    $es = Read-IEIJson (Join-Path $dd 'earnings.json') ([ordered]@{ schemaVersion = 1; events = @() })
    $es = Merge-IEIEarningsCalendar $es @(Get-IEIProp $bundle 'earningsCalendar' @())
    $ts = Get-IEIThesisStore $dd
    $metrics = Get-IEIPortfolioMetrics $positions $reg $bundle $cfg
    $cards = @{}
    foreach ($r in $metrics.rows) {
        $e = Get-IEIThesisEntry $ts $r.ticker
        if (-not $e.original -and -not $e.draftFramework) { $e.draftFramework = New-IEIDraftFramework $r.ticker $r.name $r.sector }
        $cards[$r.ticker] = Get-IEIThesisScorecard $r.ticker $e (Get-IEIProp $bundle 'actuals' @{}) (Get-IEIProp $bundle 'thesisEvidence' @{}) $cfg
    }
    # previous evaluation for change detection
    $evalPath = Join-Path $dd 'history\evaluations.jsonl'
    $prev = $null
    foreach ($ev in (Read-IEIJsonLines $evalPath)) { if ((ConvertTo-IEIDate $ev.sessionDate) -lt $session) { $prev = $ev } }
    $changes = @{}; $alerts = @()
    $th = Get-IEIProp $cfg 'alertThresholds' ([ordered]@{ dailyMovePct = 5; concentrationPct = 25 })
    foreach ($r in $metrics.rows) {
        $tk = $r.ticker; $parts = @()
        $pv = $(if ($prev) { Get-IEIProp $prev.holdings $tk } else { $null })
        if ($pv) {
            if ($null -ne $pv.price -and $null -ne $r.price) { $parts += "price $(Format-IEIPct (($r.price / $pv.price - 1) * 100)) since the $($prev.sessionDate) report" }
            if ($pv.status -ne $cards[$tk].status) { $parts += "thesis status $($pv.status) -> $($cards[$tk].status)"; $alerts += , @{ type = 'status-change'; ticker = $tk; message = "$tk thesis status changed: $($pv.status) -> $($cards[$tk].status)." } }
            else { $parts += "thesis status unchanged ($($cards[$tk].status))" }
        }
        if ($parts.Count) { $changes[$tk] = ($parts -join '; ') + '.' }
        if ($null -ne $r.dailyPct -and [math]::Abs($r.dailyPct) -ge $th.dailyMovePct) { $alerts += , @{ type = 'large-move'; ticker = $tk; message = "$tk moved $(Format-IEIPct $r.dailyPct) today (threshold $($th.dailyMovePct)%)." } }
        if ($null -ne $r.weightPct -and $r.weightPct -ge $th.concentrationPct) { $alerts += , @{ type = 'concentration'; ticker = $tk; message = "$tk is $(Format-IEIPct $r.weightPct -Unsigned) of valued portfolio (threshold $($th.concentrationPct)%)." } }
        if ($r.priceLabel -eq 'STALE' -or $r.priceLabel -eq 'UNAVAILABLE') { $alerts += , @{ type = 'data-quality'; ticker = $tk; message = "$tk price is $($r.priceLabel) for session $(Format-IEIDate $session)." } }
        if ($cards[$tk].status -eq 'INVALIDATED') { $alerts += , @{ type = 'invalidated'; ticker = $tk; message = "$tk meets a recipient invalidation criterion - review required." } }
    }
    foreach ($ev in (Get-IEIEarningsForSession $es $session)) { $alerts += , @{ type = 'earnings-today'; ticker = $ev.ticker; message = "$($ev.ticker) reports $($ev.fiscalPeriod) results today ($(Get-IEIProp $ev 'timing' 'timing n/a'))." } }
    # de-duplicate against previously issued alerts
    $alertPath = Join-Path $dd 'history\alerts.jsonl'
    $seen = @{}; foreach ($a in (Read-IEIJsonLines $alertPath)) { $seen[$a.key] = $true }
    $newAlerts = @()
    foreach ($a in $alerts) { $a.key = "$($a.type)|$($a.ticker)|$(Format-IEIDate $session)"; $a.sessionDate = (Format-IEIDate $session); if (-not $seen.ContainsKey($a.key)) { $newAlerts += , $a; $seen[$a.key] = $true } }

    $et = ConvertTo-IEIMarketTime $NowUtc
    $ctx = @{ bundle = $bundle; metrics = $metrics; config = $cfg; scorecards = $cards; thesisStore = $ts; earningsStore = $es; register = $reg
        alerts = $newAlerts; changes = $changes; decision = $Decision; generatedEt = $et.ToString('yyyy-MM-dd HH:mm', $script:Inv) + ' IST' }
    $md = New-IEIReportMarkdown $ctx
    $reportPath = Join-Path $dd "reports\$(Format-IEIDate $session).md"
    [System.IO.File]::WriteAllText($reportPath, $md, (New-Object System.Text.UTF8Encoding $false))
    # persist history
    $h = [ordered]@{}
    foreach ($r in $metrics.rows) { $h[$r.ticker] = [ordered]@{ price = $r.price; priceLabel = $r.priceLabel; status = $cards[$r.ticker].status; weightPct = $r.weightPct; returnSincePurchasePct = $r.returnSincePurchasePct; thesisDirection = (Get-IEIProp (Get-IEIProp (Get-IEIProp $bundle 'decisionReview' @{}) $r.ticker) 'thesisDirection') } }
    Add-IEIJsonLine $evalPath ([ordered]@{ sessionDate = (Format-IEIDate $session); generatedAt = $NowUtc.ToString('o'); portfolioValue = $metrics.portfolio.totalValue; holdings = $h })
    foreach ($a in $newAlerts) { Add-IEIJsonLine $alertPath $a }
    foreach ($er in @(Get-IEIProp $bundle 'earningsReports' @())) {
        if (-not $er) { continue }
        foreach ($x in @($es.events)) { if ($x.ticker -eq $er.ticker -and $x.fiscalPeriod -eq $er.fiscalPeriod) { $x.analyzed = $true; $x.reportFile = "reports/$(Format-IEIDate $session).md" } }
        Write-IEIJson (Join-Path $dd "earnings-reports\$($er.ticker)-$(($er.fiscalPeriod) -replace '[^A-Za-z0-9]', '').json") $er
    }
    Write-IEIJson (Join-Path $dd 'earnings.json') $es
    Save-IEIThesisStore $ts $dd
    Copy-Item -LiteralPath $BundlePath -Destination (Join-Path $dd "bundles\$(Format-IEIDate $session).json") -Force -ErrorAction SilentlyContinue
    $st = Read-IEIJson (Join-Path $dd 'state.json') ([ordered]@{})
    $last = ConvertTo-IEIDate (Get-IEIProp $st 'lastReportSession')
    if ($null -eq $last -or $session -gt $last) { $st.lastReportSession = (Format-IEIDate $session) }
    $st.lastRunUtc = $NowUtc.ToString('o')
    Write-IEIJson (Join-Path $dd 'state.json') $st
    return [ordered]@{ reportPath = $reportPath; alerts = $newAlerts; statuses = @($cards.Keys | ForEach-Object { "$_=$($cards[$_].status)" }); markdown = $md }
}

Export-ModuleMember -Function *-IEI*
