# IEI.Core.psm1 - core utilities, calendar, register, metrics for india-equity-intelligence
# Compatible with Windows PowerShell 5.1 and PowerShell 7+ (Windows/macOS/Linux).
# Contains NO portfolio data, NO credentials, NO network calls (see IEI.Fetch.psm1 for optional fetchers).

$script:Inv = [System.Globalization.CultureInfo]::InvariantCulture
$script:InCulture = $(try { [System.Globalization.CultureInfo]::GetCultureInfo('en-IN') } catch { [System.Globalization.CultureInfo]::InvariantCulture })
$script:Utf8NoBom = New-Object System.Text.UTF8Encoding $false
$script:SkillRoot = Split-Path -Parent $PSScriptRoot

# ---------------------------------------------------------------- generic helpers
function Get-IEIProp {
    param($Obj, [string]$Name, $Default = $null)
    if ($null -eq $Obj) { return $Default }
    if ($Obj -is [System.Collections.IDictionary]) {
        if ($Obj.Contains($Name) -and $null -ne $Obj[$Name]) { return $Obj[$Name] }
        return $Default
    }
    $p = $Obj.PSObject.Properties[$Name]
    if ($p -and $null -ne $p.Value) { return $p.Value }
    return $Default
}

function ConvertTo-IEIHash {
    param($InputObject)
    if ($null -eq $InputObject) { return $null }
    if ($InputObject -is [System.Collections.IDictionary]) {
        $h = [ordered]@{}
        foreach ($k in @($InputObject.Keys)) { $h[[string]$k] = ConvertTo-IEIHash $InputObject[$k] }
        return $h
    }
    if ($InputObject -is [System.Management.Automation.PSCustomObject]) {
        $h = [ordered]@{}
        foreach ($p in $InputObject.PSObject.Properties) { $h[$p.Name] = ConvertTo-IEIHash $p.Value }
        return $h
    }
    if ($InputObject -is [System.Collections.IEnumerable] -and -not ($InputObject -is [string])) {
        $list = @()
        foreach ($i in $InputObject) { $list += , (ConvertTo-IEIHash $i) }
        return , $list
    }
    if ($InputObject -is [datetime]) {
        # PowerShell 7.0-7.4 auto-converts ISO strings to DateTime; restore a string with the India (IST) date.
        if ($InputObject.Kind -eq [DateTimeKind]::Unspecified) {
            if ($InputObject.TimeOfDay.Ticks -eq 0) { return $InputObject.ToString('yyyy-MM-dd', $script:Inv) }
            return $InputObject.ToString('yyyy-MM-ddTHH:mm:ss', $script:Inv)
        }
        $et = [System.TimeZoneInfo]::ConvertTimeFromUtc($InputObject.ToUniversalTime(), (Get-IEIMarketZone))
        return $et.ToString('yyyy-MM-ddTHH:mm:ss', $script:Inv) + ' IST'
    }
    return $InputObject
}

$script:JsonHasDateKind = (Get-Command ConvertFrom-Json).Parameters.ContainsKey('DateKind')
function ConvertFrom-IEIJsonText {
    param([string]$Text)
    if ($script:JsonHasDateKind) { return (ConvertTo-IEIHash (ConvertFrom-Json -InputObject $Text -DateKind String)) }
    return (ConvertTo-IEIHash ($Text | ConvertFrom-Json))
}

function Read-IEIJson {
    param([string]$Path, $Default = $null)
    if (Test-Path -LiteralPath $Path) {
        $t = [System.IO.File]::ReadAllText($Path)
        if ($t.Trim()) { return (ConvertFrom-IEIJsonText $t) }
    }
    return $Default
}

function Write-IEIJson {
    param([string]$Path, $Obj)
    $dir = Split-Path -Parent $Path
    if ($dir -and -not (Test-Path -LiteralPath $dir)) { New-Item -ItemType Directory -Force -Path $dir | Out-Null }
    $json = ConvertTo-Json -InputObject $Obj -Depth 40
    $tmp = "$Path.tmp"
    [System.IO.File]::WriteAllText($tmp, $json, $script:Utf8NoBom)
    Move-Item -Force -LiteralPath $tmp -Destination $Path
}

function Add-IEIJsonLine {
    param([string]$Path, $Obj)
    $dir = Split-Path -Parent $Path
    if ($dir -and -not (Test-Path -LiteralPath $dir)) { New-Item -ItemType Directory -Force -Path $dir | Out-Null }
    $line = (ConvertTo-Json -InputObject $Obj -Depth 40 -Compress) + "`n"
    [System.IO.File]::AppendAllText($Path, $line, $script:Utf8NoBom)
}

function Read-IEIJsonLines {
    param([string]$Path)
    $out = @()
    if (Test-Path -LiteralPath $Path) {
        foreach ($l in [System.IO.File]::ReadAllLines($Path)) {
            if ($l.Trim()) { $out += , (ConvertFrom-IEIJsonText $l) }
        }
    }
    return , $out
}

function ConvertTo-IEINumber {
    param($Value)
    if ($null -eq $Value) { return $null }
    if ($Value -is [double] -or $Value -is [int] -or $Value -is [long] -or $Value -is [decimal] -or $Value -is [single]) { return [double]$Value }
    $s = [string]$Value
    $s = $s.Trim()
    if (-not $s -or $s -match '^(n/?a|null|none|-|unavailable|unknown)$') { return $null }
    $neg = $false
    if ($s -match '^\((.*)\)$') { $neg = $true; $s = $Matches[1] }
    $s = $s -replace '(?i)qty|shares|usd|avg\.?', ''
    $s = $s -replace '[\$,%\s]', ''
    $s = $s -replace '^\+', ''
    [double]$d = 0
    if ([double]::TryParse($s, [System.Globalization.NumberStyles]::Float, $script:Inv, [ref]$d)) {
        if ($neg) { $d = -$d }
        return $d
    }
    return $null
}

function ConvertTo-IEIDate {
    param($Value)
    if ($null -eq $Value) { return $null }
    if ($Value -is [datetime]) { return $Value.Date }
    $s = ([string]$Value).Trim()
    if (-not $s) { return $null }
    $formats = @('yyyy-MM-dd', 'yyyy/MM/dd', 'MM/dd/yyyy', 'M/d/yyyy', 'dd-MMM-yyyy', 'MMM d, yyyy', 'MMMM d, yyyy', 'yyyyMMdd')
    $d = [datetime]::MinValue
    if ($s.Length -ge 10 -and $s.Substring(0, 10) -match '^\d{4}-\d{2}-\d{2}$') {
        return [datetime]::ParseExact($s.Substring(0, 10), 'yyyy-MM-dd', $script:Inv)
    }
    if ([datetime]::TryParseExact($s, [string[]]$formats, $script:Inv, [System.Globalization.DateTimeStyles]::None, [ref]$d)) { return $d.Date }
    return $null
}

function Format-IEIDate { param($Date) if ($null -eq $Date) { return 'unavailable' } return ([datetime]$Date).ToString('yyyy-MM-dd', $script:Inv) }

function Format-IEIMoney {
    param($Value, [int]$Decimals = 2, [switch]$Signed)
    if ($null -eq $Value) { return 'unavailable' }
    # Rupees with Indian digit grouping (1,23,45,678.90)
    $v = [double]$Value
    $abs = [string]::Format($script:InCulture, "{0:N$Decimals}", [math]::Abs($v))
    $r = [string][char]0x20B9
    if ($v -lt 0) { return "-$r$abs" }
    if ($Signed) { return "+$r$abs" }
    return "$r$abs"
}

function Format-IEICrore {
    # INR amount -> "Rs X crore" (1 crore = 10,000,000)
    param($Value, [int]$Decimals = 0)
    if ($null -eq $Value) { return 'unavailable' }
    return "$(Format-IEIMoney ([double]$Value / 1e7) $Decimals) cr"
}

function Format-IEIPct {
    param($Value, [int]$Decimals = 2, [switch]$Unsigned)
    if ($null -eq $Value) { return 'n/a' }
    $v = [double]$Value
    $s = [string]::Format($script:Inv, "{0:N$Decimals}", $v)
    if (-not $Unsigned -and $v -gt 0) { $s = "+$s" }
    return "$s%"
}

function Format-IEINum {
    param($Value, [int]$Decimals = 2)
    if ($null -eq $Value) { return 'unavailable' }
    return [string]::Format($script:Inv, "{0:N$Decimals}", [double]$Value)
}

function Get-IEISha256 {
    param([string]$Text)
    $sha = [System.Security.Cryptography.SHA256]::Create()
    try {
        $bytes = $sha.ComputeHash($script:Utf8NoBom.GetBytes($Text))
        return (($bytes | ForEach-Object { $_.ToString('x2') }) -join '')
    } finally { $sha.Dispose() }
}

function ConvertTo-IEICanonicalJson {
    # deterministic JSON (sorted keys) used for integrity hashing of original theses
    param($Obj)
    if ($null -eq $Obj) { return 'null' }
    if ($Obj -is [System.Collections.IDictionary]) {
        $parts = foreach ($k in (@($Obj.Keys) | Sort-Object)) { (ConvertTo-Json -InputObject ([string]$k) -Compress) + ':' + (ConvertTo-IEICanonicalJson $Obj[$k]) }
        return '{' + (@($parts) -join ',') + '}'
    }
    if ($Obj -is [System.Collections.IEnumerable] -and -not ($Obj -is [string])) {
        $parts = foreach ($i in $Obj) { ConvertTo-IEICanonicalJson $i }
        return '[' + (@($parts) -join ',') + ']'
    }
    if ($Obj -is [bool]) { if ($Obj) { return 'true' } else { return 'false' } }
    if ($Obj -is [double] -or $Obj -is [int] -or $Obj -is [long] -or $Obj -is [decimal]) { return ([double]$Obj).ToString('R', $script:Inv) }
    return (ConvertTo-Json -InputObject ([string]$Obj) -Compress)
}

# ---------------------------------------------------------------- configuration / paths
function Get-IEIDefaultConfig {
    return [ordered]@{
        schemaVersion         = 1
        market                = 'NSE'
        reportTimeIST         = '18:30'
        sessionCloseIST       = '15:30'
        baseCurrency          = 'INR'
        broadBenchmarks       = @('^NSEI', '^BSESN')
        benchmarkNames        = [ordered]@{
            '^NSEI' = 'Nifty 50'; '^BSESN' = 'Sensex'; '^NSEBANK' = 'Nifty Bank'; '^CNXFMCG' = 'Nifty FMCG'; '^CNXAUTO' = 'Nifty Auto'
            '^CNXENERGY' = 'Nifty Energy'; '^CNXIT' = 'Nifty IT'; '^CNXPHARMA' = 'Nifty Pharma'; '^CNXMETAL' = 'Nifty Metal'; '^CNXREALTY' = 'Nifty Realty'
            'NIFTY_FIN_SERVICE.NS' = 'Nifty Financial Services'; '^CNXPSUBANK' = 'Nifty PSU Bank'; '^CNXINFRA' = 'Nifty Infrastructure'; '^CNXMEDIA' = 'Nifty Media'
        }
        sectorBenchmarks      = [ordered]@{
            'Banking' = '^NSEBANK'; 'Financial Services' = 'NIFTY_FIN_SERVICE.NS'; 'FMCG' = '^CNXFMCG'; 'Automobile' = '^CNXAUTO'
            'Power' = '^CNXENERGY'; 'Energy' = '^CNXENERGY'; 'Oil & Gas' = '^CNXENERGY'; 'IT' = '^CNXIT'; 'Pharma' = '^CNXPHARMA'; 'Healthcare' = '^CNXPHARMA'
            'Metals' = '^CNXMETAL'; 'Realty' = '^CNXREALTY'; 'PSU Bank' = '^CNXPSUBANK'; 'Infrastructure' = '^CNXINFRA'; 'Media' = '^CNXMEDIA'
        }
        alertThresholds       = [ordered]@{ dailyMovePct = 5; concentrationPct = 25; staleTradingDays = 1 }
        thesisTolerances      = [ordered]@{ metTolerancePct = 2; majorMissPct = 10; metTolerancePP = 0.5; majorMissPP = 2 }
        # NSE equity-segment full-day trading holidays (weekdays). NSE publishes these each December (circular NSE/CMTR/...).
        # Add the next year's list when published; until then the gate warns and the run checks whether the market traded.
        nseHolidays           = [ordered]@{
            '2026' = @(
                @{ date = '2026-01-15'; name = 'Municipal Corporation Elections in Maharashtra (added by NSE/CMTR/72260; secondary-source report)' },
                @{ date = '2026-01-26'; name = 'Republic Day' }, @{ date = '2026-03-03'; name = 'Holi' }, @{ date = '2026-03-26'; name = 'Shri Ram Navami' },
                @{ date = '2026-03-31'; name = 'Shri Mahavir Jayanti' }, @{ date = '2026-04-03'; name = 'Good Friday' }, @{ date = '2026-04-14'; name = 'Dr. Baba Saheb Ambedkar Jayanti' },
                @{ date = '2026-05-01'; name = 'Maharashtra Day' }, @{ date = '2026-05-28'; name = 'Bakri Id' }, @{ date = '2026-06-26'; name = 'Muharram' },
                @{ date = '2026-09-14'; name = 'Ganesh Chaturthi' }, @{ date = '2026-10-02'; name = 'Mahatma Gandhi Jayanti' }, @{ date = '2026-10-20'; name = 'Dussehra' },
                @{ date = '2026-11-10'; name = 'Diwali-Balipratipada' }, @{ date = '2026-11-24'; name = 'Prakash Gurpurb Sri Guru Nanak Dev' }, @{ date = '2026-12-25'; name = 'Christmas' }
            )
        }
        # Sessions on non-standard days (e.g. Muhurat trading, Budget-day Sunday). reportAfterIST overrides the report time that day.
        specialSessions       = @(
            @{ date = '2026-02-01'; name = 'Union Budget special live session (Sunday)'; reportAfterIST = '18:30' },
            @{ date = '2026-11-08'; name = 'Muhurat trading (Diwali Laxmi Pujan)'; reportAfterIST = '20:30' }
        )
        externalAlertChannels = @()
    }
}

function Get-IEIDataDir {
    param([string]$DataDir)
    if ($DataDir) { return $DataDir }
    if ($env:IEI_DATA_DIR) { return $env:IEI_DATA_DIR }
    $home_ = $HOME
    if (-not $home_) { $home_ = $env:USERPROFILE }
    return (Join-Path $home_ '.india-equity-intelligence')
}

function Get-IEIConfig {
    param([string]$DataDir)
    $cfg = Get-IEIDefaultConfig
    $p = Join-Path (Get-IEIDataDir $DataDir) 'config.json'
    $user = Read-IEIJson $p $null
    if ($user) { foreach ($k in @($user.Keys)) { $cfg[$k] = $user[$k] } }
    return $cfg
}

function Initialize-IEIDataDir {
    param([string]$DataDir)
    $d = Get-IEIDataDir $DataDir
    foreach ($sub in @('', 'history', 'reports', 'bundles', 'earnings-reports', 'cache')) {
        $p = Join-Path $d $sub
        if (-not (Test-Path -LiteralPath $p)) { New-Item -ItemType Directory -Force -Path $p | Out-Null }
    }
    $files = [ordered]@{
        'config.json'    = (Get-IEIDefaultConfig)
        'portfolio.json' = [ordered]@{ schemaVersion = 1; baseCurrency = 'INR'; securities = [ordered]@{}; transactions = @() }
        'thesis.json'    = [ordered]@{ schemaVersion = 1; theses = [ordered]@{} }
        'earnings.json'  = [ordered]@{ schemaVersion = 1; events = @() }
        'state.json'     = [ordered]@{ schemaVersion = 1; lastReportSession = $null; lastHolidayNotice = $null; onboardingComplete = $false }
    }
    foreach ($f in $files.Keys) {
        $p = Join-Path $d $f
        if (-not (Test-Path -LiteralPath $p)) { Write-IEIJson $p $files[$f] }
    }
    return $d
}

# ---------------------------------------------------------------- market calendar (NSE)
function Get-IEIHolidays {
    # Published NSE weekday holidays for a year from config; $null when that year's list is not on file.
    param([int]$Year, $Config)
    $list = Get-IEIProp (Get-IEIProp $Config 'nseHolidays' @{}) "$Year"
    if ($null -eq $list) { return $null }
    $out = @()
    foreach ($h in @($list)) { if ($h) { $out += @{ date = (ConvertTo-IEIDate (Get-IEIProp $h 'date')); name = (Get-IEIProp $h 'name' 'NSE holiday') } } }
    return $out
}

function Test-IEIHolidayListKnown {
    param([int]$Year, $Config)
    return ($null -ne (Get-IEIProp (Get-IEIProp $Config 'nseHolidays' @{}) "$Year"))
}

function Get-IEIHolidayName {
    param([datetime]$Date, $Config)
    foreach ($h in @(Get-IEIHolidays $Date.Year $Config)) { if ($h -and ([datetime]$h.date).Date -eq $Date.Date) { return $h.name } }
    return $null
}

function Get-IEISpecialSession {
    param([datetime]$Date, $Config)
    foreach ($s in @(Get-IEIProp $Config 'specialSessions' @())) { if ($s -and (ConvertTo-IEIDate (Get-IEIProp $s 'date')) -eq $Date.Date) { return $s } }
    return $null
}

function Test-IEITradingDay {
    param([datetime]$Date, $Config)
    if (Get-IEISpecialSession $Date $Config) { return $true }
    if ($Date.DayOfWeek -eq 'Saturday' -or $Date.DayOfWeek -eq 'Sunday') { return $false }
    return ($null -eq (Get-IEIHolidayName $Date $Config))
}

function Get-IEIEarlyClose {
    # India: no scheduled half-days; returns a label for special sessions, else $null
    param([datetime]$Date, $Config)
    $s = Get-IEISpecialSession $Date $Config
    if ($s) { return "special session: $(Get-IEIProp $s 'name' 'special session')" }
    return $null
}

function Get-IEIPreviousTradingDay {
    param([datetime]$Date, $Config)
    $d = $Date.Date.AddDays(-1)
    while (-not (Test-IEITradingDay $d $Config)) { $d = $d.AddDays(-1) }
    return $d
}

function Get-IEINextTradingDay {
    param([datetime]$Date, $Config)
    $d = $Date.Date.AddDays(1)
    while (-not (Test-IEITradingDay $d $Config)) { $d = $d.AddDays(1) }
    return $d
}

function Get-IEIMarketZone {
    foreach ($id in @('Asia/Kolkata', 'India Standard Time')) {
        try { return [System.TimeZoneInfo]::FindSystemTimeZoneById($id) } catch { }
    }
    throw 'Could not load the India time zone (Asia/Kolkata).'
}

function ConvertTo-IEIMarketTime {
    param([datetime]$Utc)
    $u = [datetime]::SpecifyKind($Utc, [DateTimeKind]::Utc)
    return [System.TimeZoneInfo]::ConvertTimeFromUtc($u, (Get-IEIMarketZone))
}

function Get-IEIRunDecision {
    <#
      Decides what a scheduled firing should do: full-report | holiday-notice | skip.
      Keeps exactly one report per NSE session, issues one notice on NSE holidays, catches up missed sessions.
    #>
    param([datetime]$NowUtc = [datetime]::UtcNow, $State, $Config)
    $ist = ConvertTo-IEIMarketTime $NowUtc
    $today = $ist.Date
    $rt = [string](Get-IEIProp $Config 'reportTimeIST' '18:30')
    $sp = Get-IEISpecialSession $today $Config
    if ($sp -and (Get-IEIProp $sp 'reportAfterIST')) { $rt = [string]$sp.reportAfterIST }
    $parts = $rt.Split(':')
    $cutoff = $today.AddHours([int]$parts[0]).AddMinutes([int]$parts[1])
    $last = ConvertTo-IEIDate (Get-IEIProp $State 'lastReportSession')
    $lastHol = ConvertTo-IEIDate (Get-IEIProp $State 'lastHolidayNotice')
    $tradingToday = Test-IEITradingDay $today $Config
    if ($tradingToday -and $ist -ge $cutoff) { $target = $today } else { $target = Get-IEIPreviousTradingDay $today $Config }
    $nextSession = $today
    if (-not ($tradingToday -and $ist -lt $cutoff)) { $nextSession = Get-IEINextTradingDay $today $Config }
    $res = [ordered]@{
        action = 'skip'; reason = ''; nowIst = $ist.ToString('yyyy-MM-dd HH:mm', $script:Inv) + ' IST'
        sessionDate = (Format-IEIDate $target); catchUp = $false; holiday = $null
        earlyClose = (Get-IEIEarlyClose $target $Config)
        holidayListKnown = (Test-IEIHolidayListKnown $today.Year $Config)
        warning = $null
        nextReportDue = (Format-IEIDate $nextSession) + ' ' + (Get-IEIProp $Config 'reportTimeIST' '18:30') + ' IST'
    }
    if (-not $res.holidayListKnown) { $res.warning = "NSE holiday list for $($today.Year) is not in config.json (nseHolidays). Weekdays are treated as trading days: after prefill, if the Nifty 50 has no bar for the session date, treat the day as a holiday (run mark-holiday) and add the published list." }
    $holName = Get-IEIHolidayName $today $Config
    $isWeekend = ($today.DayOfWeek -eq 'Saturday' -or $today.DayOfWeek -eq 'Sunday')

    if ($null -eq $last) {
        if ($target -eq $today) { $res.action = 'full-report'; $res.reason = 'First scheduled report.'; return $res }
    } elseif ($target -gt $last) {
        $res.action = 'full-report'
        $res.catchUp = ($target -ne $today)
        if ($res.catchUp) { $res.reason = "Catch-up: session $(Format-IEIDate $target) was not reported (app closed or run missed)." }
        else { $res.reason = 'Regular post-close report.' }
        return $res
    }
    if ($holName -and -not $isWeekend -and $ist -ge $cutoff -and ($null -eq $lastHol -or $lastHol -lt $today)) {
        $res.action = 'holiday-notice'; $res.holiday = $holName; $res.sessionDate = (Format-IEIDate $today)
        $res.reason = "NSE closed today ($holName)."
        return $res
    }
    if ($tradingToday -and $ist -lt $cutoff) { $res.reason = "Today's report is not due yet (before $rt IST)." }
    elseif ($isWeekend) { $res.reason = 'Weekend - no NSE session.' }
    elseif ($holName) { $res.reason = "NSE holiday ($holName); notice already issued or not yet due." }
    else { $res.reason = "Session $(Format-IEIDate $target) already reported." }
    $res.sessionDate = $null
    return $res
}

function Get-IEICronHint {
    <#
      The scheduler uses the machine's LOCAL time. Converts 18:30 IST to local time across a whole year (covers any
      local DST changes). Returns cron expressions for every candidate local time; the run gate keeps one report per session.
    #>
    param([string]$LocalZoneId, [string]$ReportTimeIST = '18:30', [int]$Year = 2027)
    $local = $(if ($LocalZoneId) { [System.TimeZoneInfo]::FindSystemTimeZoneById($LocalZoneId) } else { [System.TimeZoneInfo]::Local })
    $et = Get-IEIMarketZone
    $parts = $ReportTimeIST.Split(':')
    $slots = @{}
    # every Wednesday of the year covers any local DST regime
    $d = New-Object DateTime $Year, 1, 1
    while ($d.DayOfWeek -ne 'Wednesday') { $d = $d.AddDays(1) }
    while ($d.Year -eq $Year) {
        $etTime = [datetime]::SpecifyKind($d.AddHours([int]$parts[0]).AddMinutes([int]$parts[1]), [DateTimeKind]::Unspecified)
        $utc = [System.TimeZoneInfo]::ConvertTimeToUtc($etTime, $et)
        $lt = [System.TimeZoneInfo]::ConvertTimeFromUtc($utc, $local)
        $shift = ($lt.Date - $d.Date).Days
        $k = "$($lt.Minute)|$shift"
        if (-not $slots.ContainsKey($k)) { $slots[$k] = @{} }
        $slots[$k][$lt.Hour] = $true
        $d = $d.AddDays(7)
    }
    $out = @()
    foreach ($k in $slots.Keys) {
        $minute, $shift = $k.Split('|')
        $dow = switch ([int]$shift) { 1 { '2-6' } -1 { '0-4' } default { '1-5' } }
        $hours = (@($slots[$k].Keys) | Sort-Object) -join ','
        $out += "$minute $hours * * $dow"
    }
    return [ordered]@{ localZone = $local.Id; cron = @($out); note = 'Fire at every listed time; the run gate skips the non-matching firing and duplicates.' }
}

# ---------------------------------------------------------------- tickers & identity
$script:AliasCache = $null
function Get-IEITickerAliases {
    if ($null -eq $script:AliasCache) {
        $script:AliasCache = @{}
        $p = Join-Path $script:SkillRoot 'references\ticker-aliases.csv'
        if (-not (Test-Path -LiteralPath $p)) { $p = Join-Path $script:SkillRoot 'references/ticker-aliases.csv' }
        if (Test-Path -LiteralPath $p) {
            foreach ($r in (Import-Csv -LiteralPath $p)) { $script:AliasCache[$r.old.ToUpper()] = $r }
        }
    }
    return $script:AliasCache
}

$script:NameHintCache = $null
function Get-IEINameHints {
    if ($null -eq $script:NameHintCache) {
        $script:NameHintCache = @{}
        $p = Join-Path $script:SkillRoot 'references/name-hints.csv'
        if (Test-Path -LiteralPath $p) { foreach ($r in (Import-Csv -LiteralPath $p)) { $script:NameHintCache[$r.name.ToLower().Trim()] = $r } }
    }
    return $script:NameHintCache
}

function ConvertTo-IEITicker {
    <#
      Normalises NSE/BSE identifiers: "NSE:itc", "ITC.NS", "M&M", "BAJAJ-AUTO", "500325" (BSE code), and common company
      names via references/name-hints.csv. Applies renames/mergers from references/ticker-aliases.csv.
    #>
    param([string]$Raw)
    $res = [ordered]@{ input = $Raw; ticker = $null; exchangeHint = 'NSE'; shareClass = $null; renamedFrom = $null; mergerRatio = $null; notes = @(); valid = $false }
    if (-not $Raw) { $res.notes += 'Empty ticker.'; return $res }
    $hints = Get-IEINameHints
    $key = ($Raw.Trim().ToLower() -replace '\s+', ' ' -replace '\b(ltd|limited|corp|corporation of india|co)\.?$', '').Trim()
    if ($hints.ContainsKey($key)) {
        $h = $hints[$key]
        $res.notes += "Interpreted '$Raw' as NSE:$($h.symbol) ($($h.company))."
        if ($h.note) { $res.notes += $h.note }
        $s = $h.symbol.ToUpper()
    } else {
        $s = $Raw.Trim().ToUpper()
        if ($s -match '^(NSE|BSE)\s*[:\s]\s*(.+)$') { $res.exchangeHint = $Matches[1]; $s = $Matches[2].Trim() }
        if ($s -match '^(.+)\.(NS|BO)$') { $s = $Matches[1]; $res.exchangeHint = $(if ($Matches[2] -eq 'BO') { 'BSE' } else { 'NSE' }) }
        $s = $s -replace '-(EQ|BE|BZ)$', ''
        if ($s -match '^\d{6}$') { $res.exchangeHint = 'BSE'; $res.ticker = $s; $res.valid = $true; $res.notes += "BSE scrip code $s; prefer the NSE symbol if the stock is NSE-listed."; return $res }
    }
    if ($s -notmatch '^[A-Z0-9][A-Z0-9&\-]{0,19}$') { $res.notes += "'$Raw' is not a valid NSE symbol or known company name."; return $res }
    $aliases = Get-IEITickerAliases
    if ($aliases.ContainsKey($s)) {
        $a = $aliases[$s]
        if ($a.new) {
            $res.renamedFrom = $s
            $ratio = ConvertTo-IEINumber $a.ratio
            if ($ratio) {
                $res.mergerRatio = $ratio
                $res.notes += "$s merged into $($a.new) effective $($a.effective) ($($a.note)). Using $($a.new). If the quantity/cost supplied are pre-merger $s figures, record a MERGER conversion (ratio $ratio)."
            } else { $res.notes += "Symbol $s changed to $($a.new) effective $($a.effective) ($($a.note)). Using $($a.new)." }
            $s = $a.new.ToUpper()
        } else {
            $res.notes += "Symbol $s is no longer listed: $($a.note). Needs recipient review."
            $res.ticker = $s; $res.valid = $false
            return $res
        }
    }
    $res.ticker = $s; $res.valid = $true
    return $res
}

function Resolve-IEIIdentity {
    # India: identity is confirmed during research from NSE/BSE company pages and exchange filings (recorded via the bundle's identity block).
    param([string]$Ticker, [string]$DataDir)
    return [ordered]@{ ticker = $Ticker; verified = $false; note = 'Verify company name, ISIN, exchange and series from the NSE/BSE company page during research.' }
}

# ---------------------------------------------------------------- portfolio register
function Get-IEIRegister { param([string]$DataDir) return (Read-IEIJson (Join-Path (Get-IEIDataDir $DataDir) 'portfolio.json') ([ordered]@{ schemaVersion = 1; baseCurrency = 'INR'; securities = [ordered]@{}; transactions = @() })) }
function Save-IEIRegister { param($Register, [string]$DataDir) Write-IEIJson (Join-Path (Get-IEIDataDir $DataDir) 'portfolio.json') $Register }

function Add-IEISecurity {
    param($Register, [string]$Ticker, [string]$Name, [string]$Sector, [string]$Exchange, [string]$Currency = 'INR', [string]$RenamedFrom, [string]$ShareClass)
    if (-not $Register.securities) { $Register.securities = [ordered]@{} }
    if (-not $Register.securities.Contains($Ticker)) {
        $Register.securities[$Ticker] = [ordered]@{ ticker = $Ticker; name = $null; sector = $null; exchange = $null; currency = $Currency; shareClass = $null; cik = $null; identityVerified = $false; formerTickers = @() }
    }
    $sec = $Register.securities[$Ticker]
    if ($Name) { $sec.name = $Name }
    if ($Sector) { $sec.sector = $Sector }
    if ($Exchange) { $sec.exchange = $Exchange }
    if ($ShareClass) { $sec.shareClass = $ShareClass }
    if ($RenamedFrom -and -not (@($sec.formerTickers) -contains $RenamedFrom)) { $sec.formerTickers = @($sec.formerTickers) + $RenamedFrom }
    return $sec
}

function Add-IEITransaction {
    <#
      Types: SNAPSHOT (position as supplied: qty/avg cost may be null), BUY, SELL, WATCH (ticker only),
        SPLIT (ratio = new shares per old share, e.g. face value 10->2 = 5),
        BONUS (ratio = shares held after per share before, e.g. 1:1 bonus = 2, 3:2 bonus = 2.5),
        DIVIDEND (amountPerShare), RENAME (newTicker, optional ratio for share-swap mergers, e.g. HDFC->HDFCBANK 1.68),
        DEMERGER (newTicker, ratio = new-company shares per parent share, costShare = fraction of cost moved to the new company).
      Values not supplied must be passed as $null - never invent them.
    #>
    param($Register, [string]$Ticker, [ValidateSet('SNAPSHOT', 'BUY', 'SELL', 'SPLIT', 'BONUS', 'DIVIDEND', 'WATCH', 'RENAME', 'DEMERGER')][string]$Type,
        [string]$Date, $Quantity = $null, $Price = $null, [string]$PurchaseDate, $WeightPct = $null, $Ratio = $null, $AmountPerShare = $null,
        [string]$Source = 'recipient-supplied', [string]$Note, [bool]$Verified = $false, [string]$NewTicker, $CostShare = $null)
    $dateParsed = ConvertTo-IEIDate $Date
    if (-not $dateParsed) { $dateParsed = (Get-Date).Date }
    $key = "$Type|$Ticker|$(Format-IEIDate $dateParsed)"
    if ($Type -in @('SPLIT', 'BONUS', 'DIVIDEND', 'DEMERGER', 'RENAME')) {
        foreach ($t in @($Register.transactions)) { if ($t.key -eq $key) { return $null } }  # idempotent corporate actions
    }
    $seq = @($Register.transactions).Count + 1
    $txn = [ordered]@{
        id = "T$seq"; key = $key; ticker = $Ticker; type = $Type; date = (Format-IEIDate $dateParsed)
        quantity = (ConvertTo-IEINumber $Quantity); price = (ConvertTo-IEINumber $Price)
        purchaseDate = $(if ($PurchaseDate) { Format-IEIDate (ConvertTo-IEIDate $PurchaseDate) } else { $null })
        weightPct = (ConvertTo-IEINumber $WeightPct); ratio = (ConvertTo-IEINumber $Ratio); amountPerShare = (ConvertTo-IEINumber $AmountPerShare)
        newTicker = $NewTicker; costShare = (ConvertTo-IEINumber $CostShare); verified = $Verified; source = $Source; note = $Note; enteredAt = (Get-Date).ToUniversalTime().ToString('o')
    }
    $Register.transactions = @($Register.transactions) + $txn
    return $txn
}

function Get-IEIPositions {
    # Folds the transaction log into current positions. Unknown values stay $null.
    param($Register)
    $pos = [ordered]@{}
    $txns = @($Register.transactions) | Sort-Object @{ Expression = { $_.date } }, @{ Expression = { [int]($_.id.Substring(1)) } }
    foreach ($t in $txns) {
        $tk = $t.ticker
        if ($t.type -eq 'RENAME') {
            if ($pos.Contains($tk)) {
                $p = $pos[$tk]; $pos.Remove($tk); $p.ticker = $t.newTicker
                if ($null -ne $t.ratio -and $t.ratio -gt 0) {
                    if ($null -ne $p.quantity) { $p.quantity = $p.quantity * $t.ratio }
                    if ($null -ne $p.avgCost) { $p.avgCost = $p.avgCost / $t.ratio }
                    $p.splitsApplied += "merger into $($t.newTicker) at $($t.ratio) per share on $($t.date)"
                    $p.notes += "Converted from $tk via share-swap merger on $($t.date) (cost basis carried over)."
                } else { $p.notes += "Renamed from $tk on $($t.date)." }
                $pos[$t.newTicker] = $p
            }
            continue
        }
        if ($t.type -eq 'DEMERGER') {
            if ($pos.Contains($tk) -and $t.newTicker -and $null -ne $t.ratio) {
                $p = $pos[$tk]
                $share = $(if ($null -ne $t.costShare) { [double]$t.costShare } else { $null })
                $child = [ordered]@{ ticker = $t.newTicker; quantity = $null; avgCost = $null; purchaseDate = $p.purchaseDate; firstSeen = $t.date; suppliedWeightPct = $null
                    realizedPnl = 0.0; cashDividends = 0.0; dividendsComplete = $p.dividendsComplete; splitsApplied = @("demerged from $tk on $($t.date)"); notes = @(); costKnown = $p.costKnown }
                if ($null -ne $p.quantity) { $child.quantity = [math]::Floor($p.quantity * $t.ratio) }
                if ($null -ne $p.avgCost -and $null -ne $share -and $null -ne $p.quantity -and $child.quantity -gt 0) {
                    $parentCost = $p.quantity * $p.avgCost
                    $child.avgCost = ($parentCost * $share) / $child.quantity
                    $p.avgCost = ($parentCost * (1 - $share)) / $p.quantity
                } elseif ($null -eq $share) {
                    $child.avgCost = $null; $child.costKnown = $false
                    $child.notes += "Demerger cost-apportionment ratio not supplied; cost basis for $($t.newTicker) unavailable and $tk cost not reduced."
                }
                $p.splitsApplied += "demerger of $($t.newTicker) ($($t.ratio) per share) on $($t.date)"
                $pos[$t.newTicker] = $child
            }
            continue
        }
        if (-not $pos.Contains($tk)) {
            $pos[$tk] = [ordered]@{ ticker = $tk; quantity = $null; avgCost = $null; purchaseDate = $null; firstSeen = $t.date; suppliedWeightPct = $null
                realizedPnl = 0.0; cashDividends = 0.0; dividendsComplete = $true; splitsApplied = @(); notes = @(); costKnown = $true }
        }
        $p = $pos[$tk]
        switch ($t.type) {
            'WATCH' { }
            'SNAPSHOT' {
                $p.quantity = $t.quantity; $p.avgCost = $t.price; $p.costKnown = ($null -ne $t.price)
                if ($t.purchaseDate) { $p.purchaseDate = $t.purchaseDate }
                # dividends paid between purchase and this snapshot are not in the log
                if (-not $t.purchaseDate -or $t.purchaseDate -lt $t.date) { $p.dividendsComplete = $false }
                if ($null -ne $t.weightPct) { $p.suppliedWeightPct = $t.weightPct }
                $p.snapshotDate = $t.date
            }
            'BUY' {
                if (-not $p.purchaseDate) { $p.purchaseDate = $t.date }
                if ($null -eq $t.quantity) { $p.notes += "BUY on $($t.date) without quantity; quantity unknown."; $p.quantity = $null; continue }
                if ($null -ne $p.quantity -and $null -ne $p.avgCost -and $null -ne $t.price -and $p.costKnown) {
                    $newQty = $p.quantity + $t.quantity
                    $p.avgCost = (($p.quantity * $p.avgCost) + ($t.quantity * $t.price)) / $newQty
                    $p.quantity = $newQty
                } elseif ($null -eq $p.quantity -or $p.quantity -eq 0) {
                    $p.quantity = $t.quantity; $p.avgCost = $t.price; $p.costKnown = ($null -ne $t.price)
                } else {
                    $p.quantity = $p.quantity + $t.quantity; $p.avgCost = $null; $p.costKnown = $false
                    $p.notes += "Cost basis unknown after BUY on $($t.date) (missing price)."
                }
            }
            'SELL' {
                if ($null -ne $p.quantity -and $null -ne $t.quantity) {
                    if ($null -ne $p.avgCost -and $null -ne $t.price) { $p.realizedPnl += ($t.price - $p.avgCost) * $t.quantity }
                    $p.quantity = $p.quantity - $t.quantity
                    if ([math]::Abs($p.quantity) -lt 1e-9) { $p.quantity = 0.0 }
                } else { $p.notes += "SELL on $($t.date) could not be applied (quantity unknown)." }
            }
            'SPLIT' {
                if ($null -ne $t.ratio -and $t.ratio -gt 0) {
                    if ($null -ne $p.quantity) { $p.quantity = $p.quantity * $t.ratio }
                    if ($null -ne $p.avgCost) { $p.avgCost = $p.avgCost / $t.ratio }
                    $p.splitsApplied += "split $($t.ratio)-for-1 on $($t.date)"
                }
            }
            'BONUS' {
                if ($null -ne $t.ratio -and $t.ratio -gt 1) {
                    if ($null -ne $p.quantity) { $p.quantity = $p.quantity * $t.ratio }
                    if ($null -ne $p.avgCost) { $p.avgCost = $p.avgCost / $t.ratio }
                    $p.splitsApplied += "bonus issue (x$($t.ratio) shares) on $($t.date)"
                }
            }
            'DIVIDEND' {
                if ($t.verified -and $null -ne $p.quantity -and $null -ne $t.amountPerShare) { $p.cashDividends += $p.quantity * $t.amountPerShare }
                elseif (-not $t.verified) { $p.notes += "Unverified dividend on $($t.date) excluded from total return." }
            }
        }
    }
    foreach ($k in @($pos.Keys)) {
        $p = $pos[$k]
        $p.costBasis = $null
        if ($null -ne $p.quantity -and $null -ne $p.avgCost) { $p.costBasis = $p.quantity * $p.avgCost }
        $missing = @()
        if ($null -eq $p.quantity) { $missing += 'quantity' }
        if ($null -eq $p.avgCost) { $missing += 'average cost' }
        if (-not $p.purchaseDate) { $missing += 'purchase date' }
        $p.missingFields = $missing
        if ($null -ne $p.quantity -and $p.quantity -eq 0) { $p.closed = $true } else { $p.closed = $false }
    }
    return $pos
}

# ---------------------------------------------------------------- tabular import
function Read-IEIXlsx {
    # Minimal .xlsx reader (first worksheet). No Excel or external modules required.
    param([string]$Path)
    Add-Type -AssemblyName System.IO.Compression
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    $zip = [System.IO.Compression.ZipFile]::OpenRead((Resolve-Path -LiteralPath $Path).Path)
    try {
        $readEntry = { param($e) $sr = New-Object System.IO.StreamReader($e.Open()); try { $sr.ReadToEnd() } finally { $sr.Dispose() } }
        $ss = @()
        $sse = $zip.GetEntry('xl/sharedStrings.xml')
        if ($sse) { [xml]$sx = & $readEntry $sse; foreach ($si in @($sx.sst.si)) { $ss += $si.InnerText } }
        $sheet = $zip.GetEntry('xl/worksheets/sheet1.xml')
        if (-not $sheet) { $sheet = @($zip.Entries | Where-Object { $_.FullName -like 'xl/worksheets/*.xml' })[0] }
        [xml]$x = & $readEntry $sheet
        $grid = @()
        foreach ($row in @($x.worksheet.sheetData.row)) {
            if ($null -eq $row) { continue }
            $cells = @{}
            $max = -1
            foreach ($c in @($row.c)) {
                if ($null -eq $c) { continue }
                $ref = [string]$c.r
                $letters = ($ref -replace '\d', '')
                $col = 0; foreach ($ch in $letters.ToCharArray()) { $col = $col * 26 + ([int][char]$ch - 64) }
                $col -= 1
                $t = [string]$c.t
                $val = $null
                if ($t -eq 's') { $val = $ss[[int]$c.v] }
                elseif ($t -eq 'inlineStr') { $val = $c.is.InnerText }
                else { $val = [string]$c.v }
                $cells[$col] = $val
                if ($col -gt $max) { $max = $col }
            }
            $arr = @(); for ($i = 0; $i -le $max; $i++) { $arr += $cells[$i] }
            $grid += , $arr
        }
        if ($grid.Count -eq 0) { return , @() }
        $headers = $grid[0]
        $rows = @()
        for ($r = 1; $r -lt $grid.Count; $r++) {
            $o = [ordered]@{}
            for ($i = 0; $i -lt $headers.Count; $i++) { if ($headers[$i]) { $o[[string]$headers[$i]] = $(if ($i -lt $grid[$r].Count) { $grid[$r][$i] } else { $null }) } }
            $rows += , $o
        }
        return , $rows
    } finally { $zip.Dispose() }
}

$script:ColumnSynonyms = [ordered]@{
    ticker = @('ticker', 'symbol', 'stockticker', 'code', 'tickersymbol')
    name = @('name', 'company', 'companyname', 'stockname', 'security', 'description', 'holding')
    quantity = @('shares', 'qty', 'quantity', 'units', 'numberofshares', 'sharecount', 'position', 'shareqty')
    avgCost = @('avgprice', 'averageprice', 'avgcost', 'averagecost', 'costpershare', 'purchaseprice', 'averagepurchaseprice', 'buyprice', 'avg', 'avgcostpershare', 'averagecostbasis')
    invested = @('invested', 'costbasis', 'totalcost', 'amountinvested', 'investedamount')
    purchaseDate = @('purchasedate', 'date', 'buydate', 'acquired', 'tradedate', 'dateacquired')
    weightPct = @('weight', 'portfolioweight', 'weightpct', 'allocation', 'currentweight')
    sector = @('sector', 'gicssector')
    thesis = @('thesis', 'investmentthesis', 'rationale', 'originalthesis', 'whyiown')
    targetPrice = @('target', 'targetprice', 'pricetarget')
    horizon = @('horizon', 'timehorizon', 'investmenthorizon')
    risks = @('risks', 'primaryrisks', 'keyrisks')
    catalysts = @('catalysts', 'expectedcatalysts')
}
$script:IgnoredColumns = @('marketprice', 'price', 'lastprice', 'currentprice', 'currentvalue', 'marketvalue', 'totalpnl', 'pnl', 'pl', 'gain', 'return', 'dayschange', 'change', 'ltp', 'curval', 'curvalue', 'presentvalue', 'netchg', 'daychg', 'dayschg', 'unrealisedpl', 'unrealizedpl')

function ConvertFrom-IEITable {
    <# Maps arbitrary tabular rows to normalized holding records. Returns @{ records; warnings } #>
    param($Rows)
    $records = @(); $warnings = @(); $ignored = @{}
    foreach ($row in @($Rows)) {
        $rec = [ordered]@{}
        foreach ($k in @($row.Keys)) {
            $nk = ($k.ToLower() -replace '[^a-z0-9]', '')
            $matched = $false
            foreach ($field in $script:ColumnSynonyms.Keys) {
                if ($script:ColumnSynonyms[$field] -contains $nk) { if (-not $rec.Contains($field)) { $rec[$field] = $row[$k] }; $matched = $true; break }
            }
            if (-not $matched -and ($script:IgnoredColumns -contains $nk)) { $ignored[$k] = $true }
        }
        if (-not ($rec.Contains('ticker') -or $rec.Contains('name'))) { continue }
        $records += , $rec
    }
    if ($ignored.Count -gt 0) { $warnings += "Ignored broker-display columns ($((@($ignored.Keys) | Sort-Object) -join ', ')): prices and P/L are re-verified independently, never taken from the upload." }
    return @{ records = $records; warnings = $warnings }
}

function Import-IEIHoldings {
    <#
      Imports CSV/TSV/XLSX/JSON into the register as SNAPSHOT transactions (or WATCH when only a ticker is supplied).
      Thesis/target/risk columns go to the thesis register as the ORIGINAL thesis (only if none exists).
    #>
    param([string]$Path, [string]$DataDir, [string]$AsOf, [string]$Source)
    $ext = [System.IO.Path]::GetExtension($Path).ToLower()
    switch ($ext) {
        '.xlsx' { $rows = Read-IEIXlsx $Path }
        '.tsv' { $rows = @(Import-Csv -LiteralPath $Path -Delimiter "`t" | ForEach-Object { ConvertTo-IEIHash $_ }) }
        '.json' { $rows = @((Read-IEIJson $Path @())) }
        default { $rows = @(Import-Csv -LiteralPath $Path | ForEach-Object { ConvertTo-IEIHash $_ }) }
    }
    if (-not $Source) { $Source = "recipient-supplied file: $([System.IO.Path]::GetFileName($Path))" }
    return (Import-IEIRecords -Records $rows -DataDir $DataDir -AsOf $AsOf -Source $Source)
}

function Import-IEIRecords {
    param($Records, [string]$DataDir, [string]$AsOf, [string]$Source = 'recipient-supplied')
    $mapped = ConvertFrom-IEITable $Records
    $reg = Get-IEIRegister $DataDir
    $thesisStore = Get-IEIThesisStore $DataDir
    if (-not $AsOf) { $AsOf = Format-IEIDate (Get-Date) }
    $summary = [ordered]@{ imported = @(); needsTicker = @(); warnings = @($mapped.warnings); thesesRecorded = @() }
    foreach ($r in $mapped.records) {
        $rawT = [string](Get-IEIProp $r 'ticker' '')
        if (-not $rawT) { $summary.needsTicker += [string](Get-IEIProp $r 'name'); continue }
        $n = ConvertTo-IEITicker $rawT
        $summary.warnings += $n.notes
        if (-not $n.valid) { $summary.needsTicker += $rawT; continue }
        Add-IEISecurity -Register $reg -Ticker $n.ticker -Name ([string](Get-IEIProp $r 'name' '')) -Sector ([string](Get-IEIProp $r 'sector' '')) -RenamedFrom $n.renamedFrom -ShareClass $n.shareClass -Exchange $n.exchangeHint | Out-Null
        $qty = ConvertTo-IEINumber (Get-IEIProp $r 'quantity')
        $avg = ConvertTo-IEINumber (Get-IEIProp $r 'avgCost')
        $inv = ConvertTo-IEINumber (Get-IEIProp $r 'invested')
        $note = $null
        if ($null -eq $avg -and $null -ne $inv -and $null -ne $qty -and $qty -gt 0) { $avg = $inv / $qty; $note = 'Average cost derived from supplied invested amount / quantity.' }
        $w = ConvertTo-IEINumber (Get-IEIProp $r 'weightPct')
        $pd = [string](Get-IEIProp $r 'purchaseDate' '')
        if ($null -eq $qty -and $null -eq $avg -and $null -eq $w) {
            Add-IEITransaction -Register $reg -Ticker $n.ticker -Type WATCH -Date $AsOf -Source $Source | Out-Null
        } else {
            Add-IEITransaction -Register $reg -Ticker $n.ticker -Type SNAPSHOT -Date $AsOf -Quantity $qty -Price $avg -PurchaseDate $pd -WeightPct $w -Source $Source -Note $note | Out-Null
        }
        $summary.imported += $n.ticker
        $th = [string](Get-IEIProp $r 'thesis' '')
        $tp = ConvertTo-IEINumber (Get-IEIProp $r 'targetPrice')
        $hz = [string](Get-IEIProp $r 'horizon' '')
        $rk = [string](Get-IEIProp $r 'risks' '')
        $ct = [string](Get-IEIProp $r 'catalysts' '')
        if ($th -or $null -ne $tp -or $hz -or $rk -or $ct) {
            $entry = Get-IEIThesisEntry $thesisStore $n.ticker
            if (-not $entry.original) {
                $o = [ordered]@{ statement = $(if ($th) { $th } else { $null }); sourceDate = $AsOf; source = $Source; targetPrice = $tp
                    horizon = $(if ($hz) { $hz } else { $null }); risks = @(if ($rk) { $rk -split '\s*;\s*' }); catalysts = @(if ($ct) { $ct -split '\s*;\s*' }); forecasts = @(); invalidationCriteria = @() }
                Set-IEIOriginalThesis -Store $thesisStore -Ticker $n.ticker -Thesis $o | Out-Null
                $summary.thesesRecorded += $n.ticker
            }
        }
    }
    Save-IEIRegister $reg $DataDir
    Save-IEIThesisStore $thesisStore $DataDir
    return $summary
}

# ---------------------------------------------------------------- thesis register (original immutable, revisions append-only)
function Get-IEIThesisStore { param([string]$DataDir) return (Read-IEIJson (Join-Path (Get-IEIDataDir $DataDir) 'thesis.json') ([ordered]@{ schemaVersion = 1; theses = [ordered]@{} })) }
function Save-IEIThesisStore { param($Store, [string]$DataDir) Write-IEIJson (Join-Path (Get-IEIDataDir $DataDir) 'thesis.json') $Store }

function Get-IEIThesisEntry {
    param($Store, [string]$Ticker)
    if (-not $Store.theses) { $Store.theses = [ordered]@{} }
    if (-not $Store.theses.Contains($Ticker)) { $Store.theses[$Ticker] = [ordered]@{ original = $null; revisions = @(); draftFramework = $null } }
    return $Store.theses[$Ticker]
}

function Set-IEIOriginalThesis {
    param($Store, [string]$Ticker, $Thesis)
    $e = Get-IEIThesisEntry $Store $Ticker
    if ($e.original) { throw "Original thesis for $Ticker already recorded on $($e.original.recordedAt) and is immutable. Use Add-IEIThesisRevision." }
    $o = ConvertTo-IEIHash $Thesis
    if (-not $o.Contains('forecasts')) { $o.forecasts = @() }
    if (-not $o.Contains('invalidationCriteria')) { $o.invalidationCriteria = @() }
    $o.origin = 'recipient'
    $o.recordedAt = (Get-Date).ToUniversalTime().ToString('o')
    $o.integrity = Get-IEISha256 (ConvertTo-IEICanonicalJson $o)
    $e.original = $o
    $e.draftFramework = $null
    return $e
}

function Test-IEIThesisIntegrity {
    param($Entry)
    if (-not $Entry.original) { return $true }
    $copy = [ordered]@{}
    foreach ($k in @($Entry.original.Keys)) { if ($k -ne 'integrity') { $copy[$k] = $Entry.original[$k] } }
    return ((Get-IEISha256 (ConvertTo-IEICanonicalJson $copy)) -eq $Entry.original.integrity)
}

function Add-IEIThesisRevision {
    param($Store, [string]$Ticker, $Changes, [string]$Reason, [string]$SourceDate)
    $e = Get-IEIThesisEntry $Store $Ticker
    $rev = [ordered]@{ revisedAt = (Get-Date).ToUniversalTime().ToString('o'); sourceDate = $(if ($SourceDate) { $SourceDate } else { Format-IEIDate (Get-Date) }); reason = $Reason; changes = (ConvertTo-IEIHash $Changes) }
    $e.revisions = @($e.revisions) + $rev
    return $e
}

function Get-IEILatestForecasts {
    # Original forecasts overlaid with any revised forecasts (matched by metric+period). Each row keeps its provenance.
    param($Entry)
    $map = [ordered]@{}
    if ($Entry.original) { foreach ($f in @($Entry.original.forecasts)) { if ($f) { $f2 = ConvertTo-IEIHash $f; $f2.provenance = 'original'; $map["$($f.metric)|$($f.period)"] = $f2 } } }
    foreach ($r in @($Entry.revisions)) {
        if (-not $r) { continue }
        foreach ($f in @(Get-IEIProp $r.changes 'forecasts' @())) {
            if (-not $f) { continue }
            $f2 = ConvertTo-IEIHash $f; $f2.provenance = "revision $($r.sourceDate)"
            if (-not $f2.Contains('sourceDate')) { $f2.sourceDate = $r.sourceDate }
            $map["$($f.metric)|$($f.period)"] = $f2
        }
    }
    return , @($map.Values)
}

Export-ModuleMember -Function *-IEI*