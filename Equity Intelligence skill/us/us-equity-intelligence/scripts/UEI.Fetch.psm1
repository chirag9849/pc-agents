# UEI.Fetch.psm1 - OPTIONAL keyless public-data helpers. Requests contain only public ticker symbols,
# never portfolio quantities, costs or identities. Every fetched value is SINGLE-SOURCE until the research
# step cross-checks it (then sets verified=true in the bundle).
Import-Module (Join-Path $PSScriptRoot 'UEI.Core.psm1') -DisableNameChecking

$script:Inv = [System.Globalization.CultureInfo]::InvariantCulture

function Get-UEIMarketData {
    <#
      Daily bars + latest quote + split/dividend events from Yahoo Finance's public chart endpoint (unofficial).
      Returns a bundle-ready price record: price, prevClose, asOf (ET), session label, history (split-adjusted closes),
      plus candidate corporate actions (NOT auto-applied: confirm against company filings first).
    #>
    param([string]$Ticker, [string]$Range = '1y', $Config)
    $sym = $Ticker.Replace('.', '-')
    $url = "https://query1.finance.yahoo.com/v8/finance/chart/$sym" + "?range=$Range&interval=1d&events=div%2Csplits"
    $res = [ordered]@{ ok = $false; ticker = $Ticker; record = $null; candidates = @(); error = $null }
    try {
        [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
        $r = Invoke-WebRequest -Uri $url -UseBasicParsing -TimeoutSec 30 -Headers @{ 'User-Agent' = 'Mozilla/5.0 (compatible; us-equity-intelligence)' }
        $j = $r.Content | ConvertFrom-Json
        $c = $j.chart.result[0]
        if (-not $c) { $res.error = "No chart result: $($j.chart.error.description)"; return $res }
        $meta = $c.meta
        $ts = @($c.timestamp); $closes = @($c.indicators.quote[0].close)
        $qtime = ConvertTo-UEIEastern ([DateTimeOffset]::FromUnixTimeSeconds([long]$meta.regularMarketTime).UtcDateTime)
        $qdate = $qtime.Date
        $closeTime = $qdate.AddHours(16)
        $early = Get-UEIEarlyClose $qdate $Config
        if ($early) { $closeTime = $qdate.AddHours(13) }
        $session = $(if ((Test-UEITradingDay $qdate $Config) -and $qtime -ge $closeTime) { 'regular-close' } else { 'delayed-intraday' })
        $hist = @()
        for ($i = 0; $i -lt $ts.Count; $i++) {
            if ($null -eq $closes[$i]) { continue }
            $d = (ConvertTo-UEIEastern ([DateTimeOffset]::FromUnixTimeSeconds([long]$ts[$i]).UtcDateTime)).Date
            if ($d -ge $qdate) { continue }   # today's bar is represented by the quote itself
            $hist += , ([ordered]@{ date = (Format-UEIDate $d); close = [math]::Round([double]$closes[$i], 4) })
        }
        $prev = $null; if ($hist.Count) { $prev = $hist[-1].close }
        $res.record = [ordered]@{
            price = [double]$meta.regularMarketPrice; prevClose = $prev
            asOf = $qtime.ToString('yyyy-MM-ddTHH:mm:ss', $script:Inv) + ' ET'; session = $session; verified = $false
            exchange = [string]$meta.exchangeName; currency = [string]$meta.currency; instrumentType = [string]$meta.instrumentType
            source = "Yahoo Finance chart API (unofficial, single source): https://finance.yahoo.com/quote/$sym"
            history = $hist
        }
        $ev = $c.events
        if ($ev -and $ev.splits) {
            foreach ($p in $ev.splits.PSObject.Properties) {
                $s = $p.Value
                $res.candidates += , ([ordered]@{ type = 'split'; ratio = ([double]$s.numerator / [double]$s.denominator); exDate = (Format-UEIDate (ConvertTo-UEIEastern ([DateTimeOffset]::FromUnixTimeSeconds([long]$s.date).UtcDateTime))); note = 'Candidate from Yahoo events - confirm via company 8-K/IR before moving to corporateActions.' })
            }
        }
        if ($ev -and $ev.dividends) {
            foreach ($p in $ev.dividends.PSObject.Properties) {
                $dv = $p.Value
                $res.candidates += , ([ordered]@{ type = 'dividend'; amountPerShare = [double]$dv.amount; exDate = (Format-UEIDate (ConvertTo-UEIEastern ([DateTimeOffset]::FromUnixTimeSeconds([long]$dv.date).UtcDateTime))); note = 'Candidate from Yahoo events - confirm via company dividend declaration.' })
            }
        }
        $res.ok = $true
    } catch { $res.error = $_.Exception.Message }
    return $res
}

function New-UEIBundleSkeleton {
    <# Builds today's research bundle with fetched prices for holdings and benchmarks; research fields left empty for the agent. #>
    param([string]$DataDir, [string]$SessionDate)
    $cfg = Get-UEIConfig $DataDir
    $reg = Get-UEIRegister $DataDir
    $pos = Get-UEIPositions $reg
    $tickers = @($pos.Keys | Where-Object { -not $pos[$_].closed })
    $bench = @(Get-UEIProp $cfg 'broadBenchmarks' @('SPY'))
    $sectorMap = Get-UEIProp $cfg 'sectorBenchmarks' @{}
    foreach ($t in $tickers) { $sec = Get-UEIProp (Get-UEIProp $reg.securities $t) 'sector'; if ($sec -and (Get-UEIProp $sectorMap $sec)) { $bench += $sectorMap[$sec] } }
    $bench = @($bench | Select-Object -Unique)
    $b = [ordered]@{ sessionDate = $SessionDate; generatedBy = 'prefill'; prices = [ordered]@{}; benchmarks = [ordered]@{}; corporateActions = [ordered]@{}; corporateActionCandidates = [ordered]@{}
        identity = [ordered]@{}; developments = @(); actuals = [ordered]@{}; thesisEvidence = [ordered]@{}; earningsCalendar = @(); earningsReports = @(); macro = @(); valuation = [ordered]@{}
        decisionReview = [ordered]@{}; catalysts = @(); issuesToReview = @(); dataGaps = @() }
    foreach ($t in $tickers) {
        $m = Get-UEIMarketData $t '1y' $cfg
        if ($m.ok) {
            $b.prices[$t] = $m.record
            # only actions after the position entered the register: earlier ones are already reflected in supplied figures
            $since = $pos[$t].firstSeen
            $cands = @($m.candidates | Where-Object { $_.exDate -gt $since })
            if ($cands.Count) { $b.corporateActionCandidates[$t] = $cands }
            $b.identity[$t] = [ordered]@{ exchange = $m.record.exchange; currency = $m.record.currency; verified = $false; note = "instrumentType $($m.record.instrumentType) (single source)" }
            if ($m.record.currency -ne 'USD') { $b.issuesToReview += "$t quotes in $($m.record.currency), not USD - confirm listing and share class." }
        } else { $b.dataGaps += "${t}: market data fetch failed ($($m.error)); research step must source the close manually." }
    }
    foreach ($t in $bench) { $m = Get-UEIMarketData $t '1y' $cfg; if ($m.ok) { $b.benchmarks[$t] = $m.record } else { $b.dataGaps += "Benchmark ${t}: fetch failed ($($m.error))." } }
    return $b
}

function Update-UEISecCache {
    # SEC's public ticker->CIK->exchange map. SEC REQUIRES a User-Agent with a contact email for automated access;
    # the recipient must choose to set secUserAgent in config.json (e.g. "Name email@example.com"). Without it SEC returns 403.
    param([string]$DataDir)
    $cfg = Get-UEIConfig $DataDir
    $ua = Get-UEIProp $cfg 'secUserAgent' ''
    if ($ua -notmatch '@') { throw 'SEC requires a contact email in secUserAgent (config.json). Ask the recipient whether to set one; until then verify identity from IR pages / EDGAR in the browser.' }
    $dest = Join-Path (Get-UEIDataDir $DataDir) 'cache\company_tickers_exchange.json'
    $dir = Split-Path -Parent $dest
    if (-not (Test-Path -LiteralPath $dir)) { New-Item -ItemType Directory -Force -Path $dir | Out-Null }
    [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
    Invoke-WebRequest -Uri 'https://www.sec.gov/files/company_tickers_exchange.json' -UseBasicParsing -TimeoutSec 60 -OutFile $dest -Headers @{ 'User-Agent' = $ua }
    return $dest
}

Export-ModuleMember -Function *-UEI*
