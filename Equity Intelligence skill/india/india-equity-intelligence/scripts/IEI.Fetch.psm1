# IEI.Fetch.psm1 - OPTIONAL keyless public-data helpers. Requests contain only public NSE/BSE symbols,
# never portfolio quantities, costs or identities. Every fetched value is SINGLE-SOURCE until the research
# step cross-checks it (then sets verified=true in the bundle).
Import-Module (Join-Path $PSScriptRoot 'IEI.Core.psm1') -DisableNameChecking

$script:Inv = [System.Globalization.CultureInfo]::InvariantCulture

function ConvertTo-IEIYahooSymbol {
    # NSE symbol -> SYMBOL.NS ; BSE scrip code -> CODE.BO ; indices (^NSEI) and full Yahoo symbols (X.NS) unchanged
    param([string]$Ticker)
    if ($Ticker -match '^\^' -or $Ticker -match '\.(NS|BO)$') { return $Ticker }
    if ($Ticker -match '^\d{6}$') { return "$Ticker.BO" }
    return "$Ticker.NS"
}

function Get-IEIMarketData {
    <#
      Daily bars + latest quote + split/bonus/dividend events from Yahoo Finance's public chart endpoint (unofficial).
      Returns a bundle-ready price record (price, prevClose, asOf IST, session label, history of adjusted-for-splits closes)
      plus candidate corporate actions (NOT auto-applied: confirm against NSE/BSE corporate-action filings first).
    #>
    param([string]$Ticker, [string]$Range = '1y', $Config)
    $ys = ConvertTo-IEIYahooSymbol $Ticker
    $enc = [uri]::EscapeDataString($ys)
    $url = "https://query1.finance.yahoo.com/v8/finance/chart/$enc" + "?range=$Range&interval=1d&events=div%2Csplits"
    $res = [ordered]@{ ok = $false; ticker = $Ticker; yahoo = $ys; record = $null; candidates = @(); error = $null }
    try {
        [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
        $r = Invoke-WebRequest -Uri $url -UseBasicParsing -TimeoutSec 30 -Headers @{ 'User-Agent' = 'Mozilla/5.0 (compatible; india-equity-intelligence)' }
        $j = $r.Content | ConvertFrom-Json
        $c = $j.chart.result[0]
        if (-not $c) { $res.error = "No chart result: $($j.chart.error.description)"; return $res }
        $meta = $c.meta
        $ts = @($c.timestamp); $closes = @($c.indicators.quote[0].close)
        $qtime = ConvertTo-IEIMarketTime ([DateTimeOffset]::FromUnixTimeSeconds([long]$meta.regularMarketTime).UtcDateTime)
        $qdate = $qtime.Date
        $cl = ([string](Get-IEIProp $Config 'sessionCloseIST' '15:30')).Split(':')
        $closeTime = $qdate.AddHours([int]$cl[0]).AddMinutes([int]$cl[1])
        # Yahoo stamps the last trade (~15:29); once the session is over, that quote is the session's final price.
        $nowIst = ConvertTo-IEIMarketTime ([datetime]::UtcNow)
        $sessionOver = ($nowIst -ge $closeTime.AddMinutes(15))
        $session = $(if ((Test-IEITradingDay $qdate $Config) -and ($qtime -ge $closeTime -or $sessionOver)) { 'regular-close' } else { 'delayed-intraday' })
        $closeNote = 'Last traded price of the completed session; NSE official close (VWAP of last 30 min) can differ slightly - cross-check with the NSE quote page.'
        $hist = @()
        for ($i = 0; $i -lt $ts.Count; $i++) {
            if ($null -eq $closes[$i]) { continue }
            $d = (ConvertTo-IEIMarketTime ([DateTimeOffset]::FromUnixTimeSeconds([long]$ts[$i]).UtcDateTime)).Date
            if ($d -ge $qdate) { continue }   # today's bar is represented by the quote itself
            $hist += , ([ordered]@{ date = (Format-IEIDate $d); close = [math]::Round([double]$closes[$i], 4) })
        }
        $prev = $null; if ($hist.Count) { $prev = $hist[-1].close }
        $res.record = [ordered]@{
            price = [double]$meta.regularMarketPrice; prevClose = $prev
            asOf = $qtime.ToString('yyyy-MM-ddTHH:mm:ss', $script:Inv) + ' IST'; session = $session; verified = $false
            exchange = [string]$meta.exchangeName; currency = [string]$meta.currency; instrumentType = [string]$meta.instrumentType; name = [string]$meta.longName
            source = "Yahoo Finance chart API (unofficial, single source): https://finance.yahoo.com/quote/$enc"; note = $closeNote
            history = $hist
        }
        $ev = $c.events
        if ($ev -and $ev.splits) {
            foreach ($p in $ev.splits.PSObject.Properties) {
                $s = $p.Value
                $res.candidates += , ([ordered]@{ type = 'split-or-bonus'; ratio = ([double]$s.numerator / [double]$s.denominator); exDate = (Format-IEIDate (ConvertTo-IEIMarketTime ([DateTimeOffset]::FromUnixTimeSeconds([long]$s.date).UtcDateTime))); note = 'Yahoo reports splits and bonus issues alike - confirm type and ratio from the NSE/BSE corporate-action filing, then move to corporateActions as split or bonus.' })
            }
        }
        if ($ev -and $ev.dividends) {
            foreach ($p in $ev.dividends.PSObject.Properties) {
                $dv = $p.Value
                $res.candidates += , ([ordered]@{ type = 'dividend'; amountPerShare = [double]$dv.amount; exDate = (Format-IEIDate (ConvertTo-IEIMarketTime ([DateTimeOffset]::FromUnixTimeSeconds([long]$dv.date).UtcDateTime))); note = 'Confirm via the company''s record-date announcement on NSE/BSE.' })
            }
        }
        $res.ok = $true
    } catch { $res.error = $_.Exception.Message }
    return $res
}

function New-IEIBundleSkeleton {
    <# Builds today's research bundle with fetched prices for holdings and indices; research fields left empty for the agent. #>
    param([string]$DataDir, [string]$SessionDate)
    $cfg = Get-IEIConfig $DataDir
    $reg = Get-IEIRegister $DataDir
    $pos = Get-IEIPositions $reg
    $tickers = @($pos.Keys | Where-Object { -not $pos[$_].closed })
    $bench = @(Get-IEIProp $cfg 'broadBenchmarks' @('^NSEI'))
    $sectorMap = Get-IEIProp $cfg 'sectorBenchmarks' @{}
    foreach ($t in $tickers) { $sec = Get-IEIProp (Get-IEIProp $reg.securities $t) 'sector'; if ($sec -and (Get-IEIProp $sectorMap $sec)) { $bench += $sectorMap[$sec] } }
    $bench = @($bench | Select-Object -Unique)
    $b = [ordered]@{ sessionDate = $SessionDate; generatedBy = 'prefill'; prices = [ordered]@{}; benchmarks = [ordered]@{}; corporateActions = [ordered]@{}; corporateActionCandidates = [ordered]@{}
        identity = [ordered]@{}; developments = @(); actuals = [ordered]@{}; thesisEvidence = [ordered]@{}; earningsCalendar = @(); earningsReports = @(); macro = @(); valuation = [ordered]@{}
        decisionReview = [ordered]@{}; catalysts = @(); issuesToReview = @(); dataGaps = @() }
    foreach ($t in $tickers) {
        $m = Get-IEIMarketData $t '1y' $cfg
        if ($m.ok) {
            $b.prices[$t] = $m.record
            $since = $pos[$t].firstSeen
            $cands = @($m.candidates | Where-Object { $_.exDate -gt $since })
            if ($cands.Count) { $b.corporateActionCandidates[$t] = $cands }
            $b.identity[$t] = [ordered]@{ name = $m.record.name; exchange = $m.record.exchange; currency = $m.record.currency; verified = $false; note = "Yahoo $($m.yahoo) (single source) - confirm on NSE/BSE" }
            if ($m.record.currency -ne 'INR') { $b.issuesToReview += "$t quotes in $($m.record.currency), not INR - confirm listing." }
        } else { $b.dataGaps += "${t}: market data fetch failed ($($m.error)); research step must source the close manually (NSE quote page / BSE)." }
    }
    foreach ($t in $bench) { $m = Get-IEIMarketData $t '1y' $cfg; if ($m.ok) { $b.benchmarks[$t] = $m.record } else { $b.dataGaps += "Index ${t}: fetch failed ($($m.error))." } }
    # holiday detection when the year's NSE list is missing: no Nifty bar for the session date => market did not trade
    $nifty = $b.benchmarks['^NSEI']
    if ($nifty -and (ConvertTo-IEIDate $nifty.asOf) -lt (ConvertTo-IEIDate $SessionDate)) { $b.issuesToReview += "Nifty 50 has no bar for $SessionDate (latest $($nifty.asOf)). If the market was closed, run mark-holiday instead of run." }
    return $b
}

Export-ModuleMember -Function *-IEI*
