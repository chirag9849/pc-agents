# UEI.Report.psm1 - daily pipeline (bundle -> metrics -> scorecards -> report) and persistence
Import-Module (Join-Path $PSScriptRoot 'UEI.Core.psm1') -DisableNameChecking
Import-Module (Join-Path $PSScriptRoot 'UEI.Analysis.psm1') -DisableNameChecking

$script:Inv = [System.Globalization.CultureInfo]::InvariantCulture
$script:ImpactScore = @{ high = 3; medium = 2; low = 1 }

function ConvertTo-UEICell { param($Text) if ($null -eq $Text) { return '' } return (([string]$Text) -replace '\|', '\|' -replace "`r?`n", ' ') }

function Format-UEISources {
    param($Sources)
    $parts = @()
    foreach ($s in @($Sources)) {
        if (-not $s) { continue }
        $t = Get-UEIProp $s 'title' (Get-UEIProp $s 'url' 'source')
        $u = Get-UEIProp $s 'url'
        $d = Get-UEIProp $s 'date'
        $x = $(if ($u) { "[$t]($u)" } else { "$t (no link)" })
        if ($d) { $x += " ($d)" }
        $parts += $x
    }
    if ($parts.Count -eq 0) { return '_no source supplied - treat as UNVERIFIED_' }
    return ($parts -join '; ')
}

function Add-UEIDevelopmentLines {
    param($L, $Dev, [string]$Prefix = '- ')
    $L.Add("$Prefix**$($Dev.ticker) - $($Dev.headline)** (category: $(Get-UEIProp $Dev 'category' 'n/a'); impact: $(Get-UEIProp $Dev 'impact' 'n/a'))")
    $ind = '    '
    # Street Read arc: context -> what happened -> reaction -> the logic -> the view -> the other side
    if (Get-UEIProp $Dev 'context') { $L.Add("$ind- [CONTEXT] $($Dev.context)") }
    if (Get-UEIProp $Dev 'fact') { $L.Add("$ind- [FACT] $($Dev.fact)") }
    foreach ($n in @(Get-UEIProp $Dev 'numbers' @())) { $p = ConvertTo-UEIPair $n 'figure' 'meaning'; if ($p) { $L.Add("$ind- [FACT] Number to remember: **$($p[0])** - $($p[1])") } }
    if (Get-UEIProp $Dev 'marketReaction') { $L.Add("$ind- [MARKET REACTION] $($Dev.marketReaction)") }
    if (Get-UEIProp $Dev 'mechanism') { $L.Add("$ind- [INTERPRETATION - causal mechanism] $($Dev.mechanism)") }
    if (Get-UEIProp $Dev 'interpretation') { $L.Add("$ind- [INTERPRETATION] $($Dev.interpretation)") }
    if (Get-UEIProp $Dev 'view') { $L.Add("$ind- [VIEW - interpretation] $($Dev.view)") }
    if (Get-UEIProp $Dev 'against') { $L.Add("$ind- [OTHER SIDE] $($Dev.against)") }
    if (Get-UEIProp $Dev 'uncertainty') { $L.Add("$ind- [UNCERTAIN] $($Dev.uncertainty)") }
    $terms = @(@(Get-UEIProp $Dev 'terms' @()) | ForEach-Object { ConvertTo-UEIPair $_ 'term' 'meaning' } | Where-Object { $_ })
    if ($terms.Count) { $L.Add("$ind- Terms: $(($terms | ForEach-Object { "**$($_[0])** - $($_[1])" }) -join '; ')") }
    $L.Add("$ind- Sources: $(Format-UEISources (Get-UEIProp $Dev 'sources' @()))")
}

function ConvertTo-UEIPair {
    # Accepts ["a","b"] or {k1:"a", k2:"b"}; returns a 2-element array or $null
    param($Item, [string]$K1, [string]$K2)
    if ($null -eq $Item) { return $null }
    if ($Item -is [string]) { return , @($Item, '') }
    if ($Item -is [System.Collections.IList]) { if ($Item.Count -ge 2) { return , @([string]$Item[0], [string]$Item[1]) } elseif ($Item.Count -eq 1) { return , @([string]$Item[0], '') } else { return $null } }
    $a = Get-UEIProp $Item $K1; if (-not $a) { return $null }
    return , @([string]$a, [string](Get-UEIProp $Item $K2 ''))
}

# ---------- Street Read writing standard (adapted from the street-read skill's builder checks) ----------
$script:StyleBanned = @('\bnot (just|only)\b', '\bit is worth noting\b', "\bit's worth noting\b", '\bunderscor', '\bhighlighting\b', '\bpivotal\b', '\blandscape\b', '\bdelve', '\btestament\b', '\bcrucial\b', '\brobust\b', "\bin today's\b", '\bgame.?changer\b', '\bnavigat', '\bseamless', '\bboasts?\b', '\bplays? a (key|vital|crucial) role\b', '\bin conclusion\b', '\bat the end of the day\b', '\bsignals? a (new|shift)', '\bpaving the way\b', '\bmarks? a (significant|major)\b', '\bwatershed\b', '\blandmark\b', '\bunprecedented\b', '\bfurthermore\b', '\bmoreover\b', '\badditionally\b', '\bexperts say\b')
$script:StylePassive = '\b(is|are|was|were|been|being|be)\s+(\w+ly\s+)?\w+(ed|en)\s+by\b'

function Get-UEISentences {
    param([string]$Text)
    if (-not $Text) { return @() }
    $t = ($Text -replace '<[^>]+>', ' ').Trim()
    # protect common abbreviations so they do not end a sentence
    foreach ($ab in @('U.S.', 'U.K.', 'E.U.', 'Inc.', 'Corp.', 'Co.', 'Ltd.', 'vs.', 'e.g.', 'i.e.', 'approx.', 'No.', 'Mr.', 'Ms.', 'Dr.', 'Jan.', 'Feb.', 'Aug.', 'Sept.', 'Oct.', 'Nov.', 'Dec.')) { $t = $t.Replace($ab, $ab.Replace('.', [string][char]0x2024)) }
    return @([regex]::Split($t, '(?<=[.!?])\s+(?=[A-Z0-9"''])') | Where-Object { $_.Trim() })
}

function Get-UEIWordCount { param([string]$Text) if (-not $Text) { return 0 }; return @(($Text -replace '<[^>]+>', ' ').Split([char[]]" `t`r`n", [StringSplitOptions]::RemoveEmptyEntries)).Count }

function Test-UEIWritingStyle {
    <#
      Checks developments[] and macro[] text against the Street Read writing standard:
      sentences <= 28 words (average <= 18), active voice, no dashes as punctuation, no banned/inflated phrases,
      context + mechanism present for material items, view <= 100 words, <= 2 numbers to remember, 2-3 terms,
      varied openings. Returns problem strings (empty = clean). Content problems only; never edits the bundle.
    #>
    param($Bundle)
    $P = New-Object System.Collections.Generic.List[string]
    $em = [string][char]0x2014; $en = " $([char]0x2013) "
    $textFields = @('context', 'fact', 'marketReaction', 'mechanism', 'interpretation', 'view', 'against')
    $opens = @{}; $vopens = @{}; $isa = 0
    $items = @()
    $i = 0; foreach ($d in @(Get-UEIProp $Bundle 'developments' @())) { $i++; if ($d) { $items += , @{ kind = 'dev'; label = "development #$i ($(Get-UEIProp $d 'ticker' '?'): $(Get-UEIProp $d 'headline' ''))"; item = $d } } }
    $i = 0; foreach ($m in @(Get-UEIProp $Bundle 'macro' @())) { $i++; if ($m) { $items += , @{ kind = 'macro'; label = "macro #$i ($(Get-UEIProp $m 'topic' '?'))"; item = $m } } }
    foreach ($it in $items) {
        $o = $it.item; $t = $it.label
        $parts = @(); foreach ($f in $textFields) { $v = Get-UEIProp $o $f; if ($v) { $parts += [string]$v } }
        $all = ($parts -join "`n") + "`n" + [string](Get-UEIProp $o 'headline' '') + [string](Get-UEIProp $o 'topic' '')
        if ($all.Contains($em) -or $all.Contains($en)) { $P.Add("${t}: dash used as punctuation; rewrite as two sentences") }
        foreach ($b in $script:StyleBanned) { $mm = [regex]::Match($all, $b, 'IgnoreCase'); if ($mm.Success) { $P.Add("${t}: banned phrase '$($mm.Value)'") } }
        $ss = @(); foreach ($part in $parts) { $ss += @(Get-UEISentences $part) }
        $long = @($ss | Where-Object { (Get-UEIWordCount $_) -gt 28 })
        if ($long.Count) { $P.Add("${t}: $($long.Count) sentence(s) over 28 words, e.g. '$((($long[0] -split '\s+') | Select-Object -First 12) -join ' ')...'") }
        if ($ss.Count -ge 3) { $avg = (($ss | ForEach-Object { Get-UEIWordCount $_ }) | Measure-Object -Average).Average; if ($avg -gt 18) { $P.Add("${t}: average sentence $([math]::Round($avg)) words; target 12 to 16") } }
        $pv = [regex]::Matches(($all -replace '<[^>]+>', ' '), $script:StylePassive, 'IgnoreCase').Count
        if ($pv -gt 2) { $P.Add("${t}: $pv passive 'by' sentences; name who did it") }
        $imp = [string](Get-UEIProp $o 'impact' 'low')
        if ($it.kind -eq 'dev') {
            if ($imp -in @('high', 'medium')) {
                if (-not (Get-UEIProp $o 'context')) { $P.Add("${t}: missing context (what the company sells, who pays it, how it makes money)") }
                elseif (@(Get-UEISentences $o.context).Count -gt 4) { $P.Add("${t}: context over 4 sentences; keep it to the essentials") }
                if (-not (Get-UEIProp $o 'mechanism')) { $P.Add("${t}: missing mechanism (the causal chain to revenue, margins, cash flow or the multiple)") }
                if (-not (Get-UEIProp $o 'view')) { $P.Add("${t}: missing view (a first-person stance plus the one thing to watch next)") }
            }
            $vw = Get-UEIWordCount ([string](Get-UEIProp $o 'view' ''))
            if ($vw -gt 100) { $P.Add("${t}: view is $vw words; keep it under 100") }
            $nums = @(Get-UEIProp $o 'numbers' @()); if ($nums.Count -gt 2) { $P.Add("${t}: $($nums.Count) numbers to remember; max 2") }
            $tm = @(Get-UEIProp $o 'terms' @()); if ($tm.Count -gt 3) { $P.Add("${t}: $($tm.Count) terms; max 3") }
            $c = Get-UEIProp $o 'context'
            if ($c) {
                $k = ((($c -replace '<[^>]+>', ' ') -split '\s+' | Where-Object { $_ } | Select-Object -First 3) -join ' ').ToLowerInvariant(); $opens[$k] = 1 + [int]$opens[$k]
                $fs = @(Get-UEISentences $c)[0]; if ($fs -match '^\S+(\s+\S+){0,4}\s+is\s+(a|an|the)\b') { $isa++ }
            }
            $vv = Get-UEIProp $o 'view'
            if ($vv) { $k = ((($vv -split '\s+') | Where-Object { $_ } | Select-Object -First 2) -join ' ').ToLowerInvariant(); $vopens[$k] = 1 + [int]$vopens[$k] }
        } else {
            if ($imp -eq 'high' -and -not (Get-UEIProp $o 'context')) { $P.Add("${t}: missing context (teach the variable first: what it is, what moves it, who it helps or hurts)") }
        }
    }
    foreach ($k in $opens.Keys) { if ($opens[$k] -ge 3) { $P.Add("$($opens[$k]) contexts open with '$k'; vary the openings") } }
    if ($isa -gt 4) { $P.Add("$isa contexts open with 'X is a ...'; vary the openings") }
    foreach ($k in $vopens.Keys) { if ($vopens[$k] -ge 3) { $P.Add("$($vopens[$k]) views open with '$k'; vary them") } }
    return $P.ToArray()   # unrolled: callers wrap in @() (empty -> @())
}

function Format-UEIPriceCell {
    param($Row)
    if ($null -eq $Row.price) { return 'unavailable' }
    $d = Format-UEIDate (ConvertTo-UEIDate $Row.priceAsOf)
    return "$(Format-UEIMoney $Row.price) ($($Row.priceLabel), $d)"
}

function Get-UEITopDevelopments {
    param($Bundle, $MetricsRows, [int]$Count = 5)
    $w = @{}; foreach ($r in $MetricsRows) { $w[$r.ticker] = $(if ($null -ne $r.weightPct) { $r.weightPct } else { 0 }) }
    $items = @()
    foreach ($d in @(Get-UEIProp $Bundle 'developments' @())) {
        if (-not $d) { continue }
        $s = $script:ImpactScore[[string](Get-UEIProp $d 'impact' 'low')]; if (-not $s) { $s = 1 }
        $score = $s * (1 + ($w[$d.ticker] / 100))
        if ((Get-UEIProp $d 'category') -eq 'earnings') { $score += 0.5 }
        $items += , @{ score = $score; kind = 'company'; item = $d }
    }
    foreach ($m in @(Get-UEIProp $Bundle 'macro' @())) {
        if (-not $m) { continue }
        $s = $script:ImpactScore[[string](Get-UEIProp $m 'impact' 'low')]; if (-not $s) { $s = 1 }
        $items += , @{ score = $s * 1.2; kind = 'macro'; item = $m }
    }
    return , @($items | Sort-Object { $_.score } -Descending | Select-Object -First $Count)
}

function New-UEIReportMarkdown {
    param($Ctx)
    $b = $Ctx.bundle; $m = $Ctx.metrics; $cfg = $Ctx.config
    $session = ConvertTo-UEIDate $b.sessionDate
    $L = New-Object 'System.Collections.Generic.List[string]'
    $rows = @($m.rows | Sort-Object @{ Expression = { if ($null -ne $_.weightPct) { $_.weightPct } else { -1 } }; Descending = $true }, @{ Expression = { $_.ticker } })
    $cards = $Ctx.scorecards

    $L.Add("# US PORTFOLIO DAILY INTELLIGENCE $([char]0x2014) $(Format-UEIDate $session)")
    $L.Add('')
    $hdr = "Generated $($Ctx.generatedEt) | Session: $(Format-UEIDate $session) regular session"
    if ($Ctx.decision -and $Ctx.decision.earlyClose) { $hdr += " (early close $($Ctx.decision.earlyClose) ET)" }
    if ($Ctx.decision -and $Ctx.decision.catchUp) { $hdr += ' | CATCH-UP REPORT (scheduled run was missed)' }
    $L.Add("_$hdr. Labels: [CONTEXT] background, [FACT] verified/sourced, [MARKET REACTION] observed price/volume response, [INTERPRETATION] analyst inference, [VIEW] stated stance with reasoning, [FORECAST] forward-looking estimate, [SCENARIO] hypothetical, [UNCERTAIN] unresolved or single-source, [DRAFT] needs recipient confirmation. Research support only - not investment advice; no orders are placed._")
    $L.Add('')

    # A
    $L.Add('## A. PORTFOLIO SNAPSHOT'); $L.Add('')
    $L.Add('| Ticker | Last verified price | Daily change | Return since purchase | Weight | Thesis status |')
    $L.Add('|---|---|---|---|---|---|')
    foreach ($r in $rows) {
        $dc = 'n/a'
        if ($r.priceLabel -eq 'STALE') { $dc = 'n/a (price stale)' }
        elseif ($null -ne $r.dailyChange) { $dc = "$(Format-UEIMoney $r.dailyChange -Signed) ($(Format-UEIPct $r.dailyPct))" }
        $ret = 'n/a - cost basis not supplied'
        if ($null -ne $r.returnSincePurchasePct) {
            $ret = Format-UEIPct $r.returnSincePurchasePct
            if ($null -ne $r.unrealized) { $ret += " ($(Format-UEIMoney $r.unrealized -Signed))" }
            if ($null -ne $r.totalReturnPct -and [math]::Abs($r.totalReturnPct - $r.returnSincePurchasePct) -gt 0.005) { $ret += "; incl. verified dividends $(Format-UEIPct $r.totalReturnPct)" }
        } elseif ($null -eq $r.price) { $ret = 'n/a - no verified price' }
        $wt = 'n/a'
        if ($null -ne $r.weightPct) { $wt = Format-UEIPct $r.weightPct -Unsigned }
        elseif ($null -ne $r.suppliedWeightPct) { $wt = "$(Format-UEIPct $r.suppliedWeightPct -Unsigned) (recipient-supplied)" }
        $st = $cards[$r.ticker].status
        if ($cards[$r.ticker].basis -like 'qualitative*') { $st += ' (qualitative)' }
        $L.Add("| $($r.ticker) | $(Format-UEIPriceCell $r) | $dc | $ret | $wt | $st |")
    }
    $L.Add('')
    $p = $m.portfolio
    $L.Add("- Portfolio value: $(Format-UEIMoney $p.totalValue) ($($p.weightsBasis)).")
    if ($null -ne $p.unrealized) { $L.Add("- Cost basis $(Format-UEIMoney $p.totalCost); unrealized P/L $(Format-UEIMoney $p.unrealized -Signed) ($(Format-UEIPct $p.unrealizedPct)).") }
    else { $L.Add('- Unrealized P/L for the whole portfolio: unavailable (cost basis missing for at least one valued holding).') }
    if ($null -ne $p.dayPnl) { $L.Add("- Today's P/L on holdings with fresh prices: $(Format-UEIMoney $p.dayPnl -Signed) ($($p.dayPnlCoverage) holdings).") }
    if ($p.topHolding) { $L.Add("- Concentration: largest position $($p.topHolding) $(Format-UEIPct $p.topWeightPct -Unsigned); top-3 $(Format-UEIPct $p.top3WeightPct -Unsigned); HHI $(Format-UEINum $p.hhi 3) (effective number of positions $(Format-UEINum $p.effectiveN 1)).") }
    $L.Add('')
    $L.Add('| Ticker | 1W | 1M | 3M | YTD | 1M vs SPY | Sector ETF | 1M vs sector |')
    $L.Add('|---|---|---|---|---|---|---|---|')
    foreach ($r in $rows) {
        $se = $(if ($r.sectorBenchmark) { $r.sectorBenchmark } else { 'n/a' })
        $vsS = $(if ($r.relative.Contains('SPY')) { Format-UEIPct $r.relative['SPY'] } else { 'n/a' })
        $vsSec = $(if ($r.sectorBenchmark -and $r.relative.Contains($r.sectorBenchmark)) { Format-UEIPct $r.relative[$r.sectorBenchmark] } else { 'n/a' })
        $L.Add("| $($r.ticker) | $(Format-UEIPct $r.periods['1W']) | $(Format-UEIPct $r.periods['1M']) | $(Format-UEIPct $r.periods['3M']) | $(Format-UEIPct $r.periods['YTD']) | $vsS | $se | $vsSec |")
    }
    $L.Add('')
    if (@($m.benchmarks.Keys).Count) {
        $bl = @(); foreach ($k in $m.benchmarks.Keys) { $x = $m.benchmarks[$k]; $bl += "$k $(Format-UEIPct $x.dailyPct) today, $(Format-UEIPct $x.periods['YTD']) YTD" }
        $L.Add("- Benchmarks: $($bl -join '; ').")
    }
    $ahs = @($rows | Where-Object { $_.afterHours -and $null -ne (ConvertTo-UEINumber (Get-UEIProp $_.afterHours 'price')) })
    foreach ($r in $ahs) { $L.Add("- After-hours $($r.ticker): $(Format-UEIMoney (ConvertTo-UEINumber $r.afterHours.price)) as of $(Get-UEIProp $r.afterHours 'asOf' 'n/a') (AFTER-HOURS, thin liquidity; not used for valuation above).") }
    $L.Add('')

    # B
    $L.Add('## B. FIVE MOST IMPORTANT DEVELOPMENTS'); $L.Add('')
    $top = Get-UEITopDevelopments $b $rows 5
    if ($top.Count -eq 0) { $L.Add('_No material developments identified in today''s research window._') }
    $i = 1
    foreach ($t in $top) {
        if ($t.kind -eq 'company') { Add-UEIDevelopmentLines $L $t.item "$i. " }
        else {
            $mi = $t.item
            $L.Add("$i. **MACRO - $($mi.topic)** (impact: $(Get-UEIProp $mi 'impact' 'n/a'))")
            if (Get-UEIProp $mi 'context') { $L.Add("    - [CONTEXT] $($mi.context)") }
            $L.Add("    - [FACT] $($mi.fact)")
            if (Get-UEIProp $mi 'interpretation') { $L.Add("    - [INTERPRETATION] $($mi.interpretation)") }
            if (Get-UEIProp $mi 'view') { $L.Add("    - [VIEW - interpretation] $($mi.view)") }
            $L.Add("    - Sources: $(Format-UEISources (Get-UEIProp $mi 'sources' @()))")
        }
        $i++
    }
    $L.Add('')

    # C
    $L.Add('## C. COMPANY-BY-COMPANY RESEARCH'); $L.Add('')
    foreach ($r in $rows) {
        $tk = $r.ticker
        $L.Add("### $tk - $($r.name)$(if ($r.sector) { " ($($r.sector))" })")
        $L.Add("- Price: $(Format-UEIPriceCell $r). Source: $(if ($r.priceSource) { $r.priceSource } else { 'none' }).")
        $pos = "- Position: quantity $(if ($null -ne $r.quantity) { [string]::Format($script:Inv, '{0:#,0.########}', [double]$r.quantity) } else { 'unavailable' }); avg cost $(Format-UEIMoney $r.avgCost); cost basis $(Format-UEIMoney $r.costBasis); market value $(Format-UEIMoney $r.marketValue); purchase date $(if ($r.purchaseDate) { $r.purchaseDate } else { 'unavailable' })."
        $L.Add($pos)
        if (@($r.splitsApplied).Count) { $L.Add("- Corporate actions applied to cost basis: $(@($r.splitsApplied) -join ', ') (quantity and average cost split-adjusted; total cost unchanged).") }
        if ($r.returnNote) { $L.Add("- Note: $($r.returnNote)") }
        $devs = @(@(Get-UEIProp $b 'developments' @()) | Where-Object { $_ -and $_.ticker -eq $tk })
        if ($devs.Count) { $L.Add('- Developments:'); foreach ($d in $devs) { Add-UEIDevelopmentLines $L $d '  - ' } }
        else { $L.Add('- Developments: no material company-specific items identified in today''s research window.') }
        $val = Get-UEIProp (Get-UEIProp $b 'valuation' @{}) $tk
        if ($val) {
            $vp = @(); foreach ($k in $val.Keys) { if ($k -notin @('source', 'sources', 'asOf')) { $vp += "$k $(if ($val[$k] -is [ValueType] -and -not ($val[$k] -is [bool])) { Format-UEINum $val[$k] } else { $val[$k] })" } }
            $L.Add("- Valuation [FACT unless labelled]: $($vp -join '; ') (as of $(Get-UEIProp $val 'asOf' 'n/a'); source: $(Get-UEIProp $val 'source' 'unverified')).")
            $fe = ConvertTo-UEINumber (Get-UEIProp $val 'forwardEps'); $fpe = ConvertTo-UEINumber (Get-UEIProp $val 'forwardPE')
            if ($fe -and $fpe -and $r.price) {
                $g = Get-UEIValuationGrid -Eps $fe -CenterMultiple $fpe -Price $r.price
                $L.Add("- [SCENARIO] Valuation sensitivity (implied price = forward EPS x P/E; EPS basis: $(Get-UEIProp $val 'forwardEpsBasis' 'unlabelled'); not a price target):")
                $L.Add('')
                $L.Add("  | EPS \ P/E | $(($g.multiples | ForEach-Object { Format-UEINum $_ 1 }) -join ' | ') |")
                $L.Add("  |---|$((@($g.multiples) | ForEach-Object { '---' }) -join '|')|")
                foreach ($gr in $g.rows) {
                    $cellsTxt = @($gr.cells | ForEach-Object { "$(Format-UEIMoney $_.implied) ($(Format-UEIPct $_.vsPricePct 0))" })
                    $L.Add("  | $(Format-UEIMoney $gr.eps) ($(Format-UEIPct ($gr.epsShift * 100) 0)) | $($cellsTxt -join ' | ') |")
                }
                $L.Add('')
            }
        }
        $dr = Get-UEIProp (Get-UEIProp $b 'decisionReview' @{}) $tk
        $chg = $Ctx.changes[$tk]
        $L.Add('- Decision review (research support, not an instruction):')
        $L.Add("  - What changed since the last analysis: $(if ($chg) { $chg } else { 'first evaluation on record.' })$(if (Get-UEIProp $dr 'changed') { ' Research: ' + $dr.changed })")
        $L.Add("  - Thesis stronger or weaker: $(Get-UEIProp $dr 'thesisDirection' 'not assessed') [INTERPRETATION]")
        $L.Add("  - Valuation reassessment needed: $(Get-UEIProp $dr 'valuation' 'not assessed') [INTERPRETATION]")
        $L.Add("  - Forecast assumptions still defensible: $(Get-UEIProp $dr 'assumptions' 'not assessed') [INTERPRETATION]")
        $L.Add("  - Analysis that could justify maintaining / reducing / increasing exposure: $(Get-UEIProp $dr 'furtherAnalysis' 'not assessed')")
        $L.Add("  - Upcoming events that could change the assessment: $(Get-UEIProp $dr 'upcomingEvents' 'see section H')")
        foreach ($sc in @(Get-UEIProp $dr 'scenarios' @())) {
            if (-not $sc) { continue }
            $L.Add("  - [SCENARIO] $($sc.name): $($sc.assumption)$(if ($null -ne (Get-UEIProp $sc 'impliedValue')) { ' -> implied value ' + (Format-UEIMoney (ConvertTo-UEINumber $sc.impliedValue)) })")
        }
        foreach ($rk in @(Get-UEIProp $dr 'risks' @())) { if ($rk) { $L.Add("  - Risk consideration: $rk") } }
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
            $L.Add("- Original thesis (recorded $(Format-UEIDate (ConvertTo-UEIDate $o.recordedAt)), source date $(Get-UEIProp $o 'sourceDate' 'unavailable')): $(if ($o.statement) { '"' + $o.statement + '"' } else { 'statement not supplied' })")
            if (Get-UEIProp $o 'authorship') { $L.Add("- Authorship: $($o.authorship)") }
            if ($null -ne (Get-UEIProp $o 'targetPrice')) { $L.Add("- Recipient target price $(Format-UEIMoney (ConvertTo-UEINumber $o.targetPrice)), horizon $(Get-UEIProp $o 'horizon' 'unavailable') [FORECAST - recipient].") }
            $revs = @($Ctx.thesisStore.theses[$r.ticker].revisions | Where-Object { $_ })
            if ($revs.Count) { $L.Add("- Revisions on file: $($revs.Count) (latest $($revs[-1].sourceDate): $($revs[-1].reason)). Original preserved separately.") }
        }
        if (@($c.rows).Count) {
            $L.Add('')
            $L.Add('| Metric | Period | Original/latest expectation (source, date) | Latest actual (source) | Variance | Assessment |')
            $L.Add('|---|---|---|---|---|---|')
            foreach ($x in $c.rows) {
                $u = $(if ($x.unit -eq 'pct') { '%' } else { " $($x.unit)" })
                $exp = "$(Format-UEINum $x.expected)$u ($($x.provenance); $($x.expectedSource), $(if ($x.expectedDate) { $x.expectedDate } else { 'undated' }))"
                $act = $(if ($null -ne $x.actual) { "$(Format-UEINum $x.actual)$u ($(ConvertTo-UEICell $x.actualSource))" } else { 'not yet reported' })
                $var = $(if ($null -ne $x.variance) { "$(if ($x.variance -gt 0) { '+' })$(Format-UEINum $x.variance) $($x.varianceUnit)" } else { 'n/a' })
                $L.Add("| $($x.metric) | $($x.period) | $(ConvertTo-UEICell $exp) | $act | $var | $($x.assessment) |")
            }
            $L.Add('')
        }
        if ($null -ne $r.returnSincePurchasePct) { $L.Add("- Stock-price context (not used for status): $(Format-UEIPct $r.returnSincePurchasePct) since purchase.") }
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
    $upcoming = @(@($Ctx.earningsStore.events) | Where-Object { $_ -and (ConvertTo-UEIDate $_.date) -ge $session } | Sort-Object { $_.date })
    if ($upcoming.Count) {
        $L.Add('| Ticker | Fiscal period | Date | Timing | Status | Source |'); $L.Add('|---|---|---|---|---|---|')
        foreach ($e in $upcoming) { $L.Add("| $($e.ticker) | $($e.fiscalPeriod) | $($e.date) | $(Get-UEIProp $e 'timing' 'n/a') | $(if (Get-UEIProp $e 'confirmed' $false) { 'CONFIRMED by company' } else { 'ESTIMATED - unconfirmed' }) | $(Format-UEISources @(Get-UEIProp $e 'source')) |") }
    } else { $L.Add('_No upcoming earnings dates on record. Research step must refresh dates from investor-relations pages._') }
    $L.Add('')
    $todayEv = Get-UEIEarningsForSession $Ctx.earningsStore $session
    $reports = @(Get-UEIProp $b 'earningsReports' @())
    foreach ($ev in $todayEv) {
        if (-not (@($reports | Where-Object { $_ -and $_.ticker -eq $ev.ticker }).Count)) { $L.Add("- $($ev.ticker) $($ev.fiscalPeriod) results scheduled today ($(Get-UEIProp $ev 'timing' 'timing n/a')) - not yet available or not verified at report time. Will be analysed in the next run.") }
    }
    foreach ($er in $reports) {
        if (-not $er) { continue }
        $L.Add("### Earnings: $($er.ticker) $($er.fiscalPeriod) (released $($er.releaseDate))")
        $L.Add("- Official documents: $(Format-UEISources (Get-UEIProp $er 'officialLinks' @()))")
        $L.Add('')
        $L.Add('| Metric | Reported | Consensus (source) | Surprise | YoY growth |'); $L.Add('|---|---|---|---|---|')
        foreach ($k in @('revenue', 'epsGaap', 'epsAdjusted', 'operatingIncome', 'freeCashFlow')) {
            $mm = Get-UEIProp $er $k
            if (-not $mm) { continue }
            $sur = Get-UEIEarningsSurprise (Get-UEIProp $mm 'actual') (Get-UEIProp $mm 'consensus')
            $gr = Get-UEIGrowth (Get-UEIProp $mm 'actual') (Get-UEIProp $mm 'priorYear')
            $isPs = ($k -like 'eps*')
            $fmt = { param($v) if ($null -eq $v) { 'unavailable' } elseif ($isPs) { Format-UEIMoney $v } else { "$(Format-UEIMoney ($v / 1e9)) bn" } }
            $consTxt = $(if ($sur.available) { "$(& $fmt $sur.consensus) ($(Get-UEIProp $mm 'consensusSource' 'source n/a'))" } else { 'not verified' })
            $surTxt = $(if ($sur.available) { Format-UEIPct $sur.surprisePct } else { 'n/a' })
            $L.Add("| $k | $(& $fmt (ConvertTo-UEINumber (Get-UEIProp $mm 'actual'))) | $consTxt | $surTxt | $(Format-UEIPct $gr) |")
        }
        $L.Add('')
        foreach ($sec in @(@('segments', 'Operating and segment performance'), @('guidance', 'Guidance changes and management commentary'), @('cashFlowBalanceSheet', 'Cash flow and balance sheet'), @('nonRecurring', 'Nonrecurring items and GAAP vs adjusted'), @('thesisImplications', 'Investment thesis implications [INTERPRETATION]'), @('callTakeaways', 'Earnings-call takeaways (verified transcript content only)'), @('openQuestions', 'Questions that remain unanswered'))) {
            $vals = @(Get-UEIProp $er $sec[0] @())
            if ($vals.Count -eq 0) { $L.Add("- $($sec[1]): not available / not verified.") }
            else { $L.Add("- $($sec[1]):"); foreach ($v in $vals) { $L.Add("    - $v") } }
        }
        $L.Add('')
    }

    # F
    $L.Add('## F. MACRO DEVELOPMENTS AND PORTFOLIO EXPOSURES'); $L.Add('')
    $macro = @(Get-UEIProp $b 'macro' @() | Where-Object { $_ })
    if ($macro.Count -eq 0) { $L.Add('_No material macro developments identified today._') }
    foreach ($mi in $macro) {
        $L.Add("- **$($mi.topic)** - [FACT] $($mi.fact)")
        if (Get-UEIProp $mi 'context') { $L.Add("    - [CONTEXT] $($mi.context)") }
        if (Get-UEIProp $mi 'interpretation') { $L.Add("    - [INTERPRETATION] $($mi.interpretation)") }
        if (Get-UEIProp $mi 'view') { $L.Add("    - [VIEW - interpretation] $($mi.view)") }
        foreach ($s in @(Get-UEIProp $mi 'sensitivity' @())) { if ($s) { $L.Add("    - Exposure - $($s.target) ($(Get-UEIProp $s 'direction' 'direction n/a')): $($s.why)") } }
        $L.Add("    - Sources: $(Format-UEISources (Get-UEIProp $mi 'sources' @()))")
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
        $sec = Get-UEIProp $Ctx.register.securities $r.ticker
        if ($sec -and -not (Get-UEIProp $sec 'identityVerified' $false)) { $gItems += "$($r.ticker): listing/identity not yet verified against SEC registrant data." }
        if ($sec -and @(Get-UEIProp $sec 'formerTickers' @()).Count) { $gItems += "$($r.ticker): formerly $(@($sec.formerTickers) -join ', ') - history and filings searched under both symbols." }
    }
    foreach ($g in @(Get-UEIProp $b 'issuesToReview' @())) { if ($g) { $gItems += $g } }
    if ($gItems.Count -eq 0) { $L.Add('_No thesis status changes or open issues._') } else { foreach ($g in $gItems) { $L.Add("- $g") } }
    $L.Add('')

    # H
    $L.Add('## H. UPCOMING CATALYSTS'); $L.Add('')
    $cats = @()
    foreach ($c in @(Get-UEIProp $b 'catalysts' @())) { if ($c) { $cats += , @{ date = $c.date; text = "$($c.ticker): $($c.event) $(if (Get-UEIProp $c 'confirmed' $false) { '(CONFIRMED)' } else { '(EXPECTED - unconfirmed)' })" } } }
    foreach ($e in $upcoming) { $cats += , @{ date = $e.date; text = "$($e.ticker): $($e.fiscalPeriod) earnings $(Get-UEIProp $e 'timing' '') $(if (Get-UEIProp $e 'confirmed' $false) { '(CONFIRMED)' } else { '(ESTIMATED)' })" } }
    $cats = @($cats | Sort-Object { $_.date })
    if ($cats.Count -eq 0) { $L.Add('_No catalysts on record._') } else { foreach ($c in $cats) { $L.Add("- $($c.date) - $($c.text)") } }
    $L.Add('')

    # I
    $L.Add('## I. DATA FRESHNESS AND SOURCE LINKS'); $L.Add('')
    $L.Add('| Instrument | Price | Label | As of | Source |'); $L.Add('|---|---|---|---|---|')
    foreach ($r in $rows) { $L.Add("| $($r.ticker) | $(Format-UEIMoney $r.price) | $($r.priceLabel) | $(if ($r.priceAsOf) { $r.priceAsOf } else { 'n/a' }) | $(ConvertTo-UEICell $(if ($r.priceSource) { $r.priceSource } else { 'none' })) |") }
    foreach ($k in $m.benchmarks.Keys) { $br = $b.benchmarks[$k]; $L.Add("| $k (benchmark) | $(Format-UEIMoney (ConvertTo-UEINumber (Get-UEIProp $br 'price'))) | $($m.benchmarks[$k].label) | $(Get-UEIProp $br 'asOf' 'n/a') | $(ConvertTo-UEICell (Get-UEIProp $br 'source' 'none')) |") }
    $L.Add('')
    foreach ($g in @(Get-UEIProp $b 'dataGaps' @())) { if ($g) { $L.Add("- Data gap: $g") } }
    $all = @{}
    foreach ($d in @(Get-UEIProp $b 'developments' @()) + @(Get-UEIProp $b 'macro' @())) { foreach ($s in @(Get-UEIProp $d 'sources' @())) { $u = Get-UEIProp $s 'url'; if ($u -and -not $all.ContainsKey($u)) { $all[$u] = $s } } }
    foreach ($er in $reports) { foreach ($s in @(Get-UEIProp $er 'officialLinks' @())) { $u = Get-UEIProp $s 'url'; if ($u -and -not $all.ContainsKey($u)) { $all[$u] = $s } } }
    if ($all.Count) { $L.Add(''); $L.Add('Sources consulted:'); foreach ($u in ($all.Keys | Sort-Object)) { $L.Add("- $(Format-UEISources @($all[$u]))") } }
    $L.Add('')
    $L.Add('_Prices: VERIFIED CLOSE = regular-session close confirmed by two sources; CLOSE (single source) = one source; STALE = older than the session date (never shown as current); AFTER-HOURS/DELAYED quotes are labelled and never treated as the close. Quantities and cost basis come only from the recipient''s register; broker screenshots are not price sources. This report is research support, not personalised investment advice, and makes no claim about future returns._')
    return ($L -join "`n")
}

function New-UEIHolidayNotice {
    param([string]$DataDir, $Decision)
    $es = Read-UEIJson (Join-Path (Get-UEIDataDir $DataDir) 'earnings.json') ([ordered]@{ events = @() })
    $today = ConvertTo-UEIDate $Decision.sessionDate
    $L = New-Object 'System.Collections.Generic.List[string]'
    $L.Add("# US PORTFOLIO DAILY INTELLIGENCE $([char]0x2014) $(Format-UEIDate $today)")
    $L.Add('')
    $L.Add("US equity markets are closed today: $($Decision.holiday). No new regular-session prices; no portfolio snapshot is produced. Next report due $($Decision.nextReportDue).")
    $up = @(@($es.events) | Where-Object { $_ -and (ConvertTo-UEIDate $_.date) -ge $today -and (ConvertTo-UEIDate $_.date) -le $today.AddDays(14) } | Sort-Object { $_.date })
    if ($up.Count) { $L.Add(''); $L.Add('Earnings in the next 14 days:'); foreach ($e in $up) { $L.Add("- $($e.date) $($e.ticker) $($e.fiscalPeriod) $(if (Get-UEIProp $e 'confirmed' $false) { '(confirmed)' } else { '(estimated)' })") } }
    return ($L -join "`n")
}

function Invoke-UEIDailyRun {
    param([string]$DataDir, [string]$BundlePath, $Decision, [datetime]$NowUtc = [datetime]::UtcNow)
    $dd = Initialize-UEIDataDir $DataDir
    $cfg = Get-UEIConfig $dd
    $bundle = Read-UEIJson $BundlePath $null
    if (-not $bundle -or -not $bundle.sessionDate) { throw "Bundle $BundlePath is missing or has no sessionDate." }
    $session = ConvertTo-UEIDate $bundle.sessionDate
    if (-not (Test-UEITradingDay $session $cfg)) { throw "Bundle sessionDate $($bundle.sessionDate) is not an NYSE trading day." }
    $reg = Get-UEIRegister $dd
    # verified corporate actions from research -> register (idempotent)
    $ca = Get-UEIProp $bundle 'corporateActions' ([ordered]@{})
    foreach ($tk in @($ca.Keys)) {
        foreach ($a in @($ca[$tk])) {
            if (-not $a) { continue }
            $src = Get-UEIProp $a 'source'
            if ($a.type -eq 'split') { if ($src) { Add-UEITransaction -Register $reg -Ticker $tk -Type SPLIT -Date $a.exDate -Ratio $a.ratio -Source $src -Verified $true | Out-Null } }
            elseif ($a.type -eq 'dividend') { Add-UEITransaction -Register $reg -Ticker $tk -Type DIVIDEND -Date $a.exDate -AmountPerShare $a.amountPerShare -Source $(if ($src) { $src } else { 'unsourced' }) -Verified ([bool]$src) | Out-Null }
        }
    }
    foreach ($tk in @((Get-UEIProp $bundle 'identity' ([ordered]@{})).Keys)) {
        $idr = $bundle.identity[$tk]
        if ($reg.securities.Contains($tk)) {
            $s = $reg.securities[$tk]
            foreach ($k in @('name', 'exchange', 'cik', 'sector', 'currency')) { if (Get-UEIProp $idr $k) { $s[$k] = $idr[$k] } }
            if (Get-UEIProp $idr 'verified' $false) { $s.identityVerified = $true }
        }
    }
    Save-UEIRegister $reg $dd
    $positions = Get-UEIPositions $reg
    $es = Read-UEIJson (Join-Path $dd 'earnings.json') ([ordered]@{ schemaVersion = 1; events = @() })
    $es = Merge-UEIEarningsCalendar $es @(Get-UEIProp $bundle 'earningsCalendar' @())
    $ts = Get-UEIThesisStore $dd
    $metrics = Get-UEIPortfolioMetrics $positions $reg $bundle $cfg
    $cards = @{}
    foreach ($r in $metrics.rows) {
        $e = Get-UEIThesisEntry $ts $r.ticker
        if (-not $e.original -and -not $e.draftFramework) { $e.draftFramework = New-UEIDraftFramework $r.ticker $r.name $r.sector }
        $cards[$r.ticker] = Get-UEIThesisScorecard $r.ticker $e (Get-UEIProp $bundle 'actuals' @{}) (Get-UEIProp $bundle 'thesisEvidence' @{}) $cfg
    }
    # previous evaluation for change detection
    $evalPath = Join-Path $dd 'history\evaluations.jsonl'
    $prev = $null
    foreach ($ev in (Read-UEIJsonLines $evalPath)) { if ((ConvertTo-UEIDate $ev.sessionDate) -lt $session) { $prev = $ev } }
    $changes = @{}; $alerts = @()
    $th = Get-UEIProp $cfg 'alertThresholds' ([ordered]@{ dailyMovePct = 5; concentrationPct = 25 })
    foreach ($r in $metrics.rows) {
        $tk = $r.ticker; $parts = @()
        $pv = $(if ($prev) { Get-UEIProp $prev.holdings $tk } else { $null })
        if ($pv) {
            if ($null -ne $pv.price -and $null -ne $r.price) { $parts += "price $(Format-UEIPct (($r.price / $pv.price - 1) * 100)) since the $($prev.sessionDate) report" }
            if ($pv.status -ne $cards[$tk].status) { $parts += "thesis status $($pv.status) -> $($cards[$tk].status)"; $alerts += , @{ type = 'status-change'; ticker = $tk; message = "$tk thesis status changed: $($pv.status) -> $($cards[$tk].status)." } }
            else { $parts += "thesis status unchanged ($($cards[$tk].status))" }
        }
        if ($parts.Count) { $changes[$tk] = ($parts -join '; ') + '.' }
        if ($null -ne $r.dailyPct -and [math]::Abs($r.dailyPct) -ge $th.dailyMovePct) { $alerts += , @{ type = 'large-move'; ticker = $tk; message = "$tk moved $(Format-UEIPct $r.dailyPct) today (threshold $($th.dailyMovePct)%)." } }
        if ($null -ne $r.weightPct -and $r.weightPct -ge $th.concentrationPct) { $alerts += , @{ type = 'concentration'; ticker = $tk; message = "$tk is $(Format-UEIPct $r.weightPct -Unsigned) of valued portfolio (threshold $($th.concentrationPct)%)." } }
        if ($r.priceLabel -eq 'STALE' -or $r.priceLabel -eq 'UNAVAILABLE') { $alerts += , @{ type = 'data-quality'; ticker = $tk; message = "$tk price is $($r.priceLabel) for session $(Format-UEIDate $session)." } }
        if ($cards[$tk].status -eq 'INVALIDATED') { $alerts += , @{ type = 'invalidated'; ticker = $tk; message = "$tk meets a recipient invalidation criterion - review required." } }
    }
    foreach ($ev in (Get-UEIEarningsForSession $es $session)) { $alerts += , @{ type = 'earnings-today'; ticker = $ev.ticker; message = "$($ev.ticker) reports $($ev.fiscalPeriod) results today ($(Get-UEIProp $ev 'timing' 'timing n/a'))." } }
    # de-duplicate against previously issued alerts
    $alertPath = Join-Path $dd 'history\alerts.jsonl'
    $seen = @{}; foreach ($a in (Read-UEIJsonLines $alertPath)) { $seen[$a.key] = $true }
    $newAlerts = @()
    foreach ($a in $alerts) { $a.key = "$($a.type)|$($a.ticker)|$(Format-UEIDate $session)"; $a.sessionDate = (Format-UEIDate $session); if (-not $seen.ContainsKey($a.key)) { $newAlerts += , $a; $seen[$a.key] = $true } }

    $et = ConvertTo-UEIEastern $NowUtc
    $ctx = @{ bundle = $bundle; metrics = $metrics; config = $cfg; scorecards = $cards; thesisStore = $ts; earningsStore = $es; register = $reg
        alerts = $newAlerts; changes = $changes; decision = $Decision; generatedEt = $et.ToString('yyyy-MM-dd HH:mm', $script:Inv) + ' ET' }
    $md = New-UEIReportMarkdown $ctx
    $reportPath = Join-Path $dd "reports\$(Format-UEIDate $session).md"
    [System.IO.File]::WriteAllText($reportPath, $md, (New-Object System.Text.UTF8Encoding $false))
    # persist history
    $h = [ordered]@{}
    foreach ($r in $metrics.rows) { $h[$r.ticker] = [ordered]@{ price = $r.price; priceLabel = $r.priceLabel; status = $cards[$r.ticker].status; weightPct = $r.weightPct; returnSincePurchasePct = $r.returnSincePurchasePct; thesisDirection = (Get-UEIProp (Get-UEIProp (Get-UEIProp $bundle 'decisionReview' @{}) $r.ticker) 'thesisDirection') } }
    Add-UEIJsonLine $evalPath ([ordered]@{ sessionDate = (Format-UEIDate $session); generatedAt = $NowUtc.ToString('o'); portfolioValue = $metrics.portfolio.totalValue; holdings = $h })
    foreach ($a in $newAlerts) { Add-UEIJsonLine $alertPath $a }
    foreach ($er in @(Get-UEIProp $bundle 'earningsReports' @())) {
        if (-not $er) { continue }
        foreach ($x in @($es.events)) { if ($x.ticker -eq $er.ticker -and $x.fiscalPeriod -eq $er.fiscalPeriod) { $x.analyzed = $true; $x.reportFile = "reports/$(Format-UEIDate $session).md" } }
        Write-UEIJson (Join-Path $dd "earnings-reports\$($er.ticker)-$(($er.fiscalPeriod) -replace '[^A-Za-z0-9]', '').json") $er
    }
    Write-UEIJson (Join-Path $dd 'earnings.json') $es
    Save-UEIThesisStore $ts $dd
    Copy-Item -LiteralPath $BundlePath -Destination (Join-Path $dd "bundles\$(Format-UEIDate $session).json") -Force -ErrorAction SilentlyContinue
    $st = Read-UEIJson (Join-Path $dd 'state.json') ([ordered]@{})
    $last = ConvertTo-UEIDate (Get-UEIProp $st 'lastReportSession')
    if ($null -eq $last -or $session -gt $last) { $st.lastReportSession = (Format-UEIDate $session) }
    $st.lastRunUtc = $NowUtc.ToString('o')
    Write-UEIJson (Join-Path $dd 'state.json') $st
    return [ordered]@{ reportPath = $reportPath; alerts = $newAlerts; statuses = @($cards.Keys | ForEach-Object { "$_=$($cards[$_].status)" }); markdown = $md }
}

Export-ModuleMember -Function *-UEI*
