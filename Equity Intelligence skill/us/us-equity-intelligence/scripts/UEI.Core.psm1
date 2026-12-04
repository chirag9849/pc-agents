# UEI.Core.psm1 - core utilities, calendar, register, metrics for us-equity-intelligence
# Compatible with Windows PowerShell 5.1 and PowerShell 7+ (Windows/macOS/Linux).
# Contains NO portfolio data, NO credentials, NO network calls (see UEI.Fetch.psm1 for optional fetchers).

$script:Inv = [System.Globalization.CultureInfo]::InvariantCulture
$script:Utf8NoBom = New-Object System.Text.UTF8Encoding $false
$script:SkillRoot = Split-Path -Parent $PSScriptRoot

# ---------------------------------------------------------------- generic helpers
function Get-UEIProp {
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

function ConvertTo-UEIHash {
    param($InputObject)
    if ($null -eq $InputObject) { return $null }
    if ($InputObject -is [System.Collections.IDictionary]) {
        $h = [ordered]@{}
        foreach ($k in @($InputObject.Keys)) { $h[[string]$k] = ConvertTo-UEIHash $InputObject[$k] }
        return $h
    }
    if ($InputObject -is [System.Management.Automation.PSCustomObject]) {
        $h = [ordered]@{}
        foreach ($p in $InputObject.PSObject.Properties) { $h[$p.Name] = ConvertTo-UEIHash $p.Value }
        return $h
    }
    if ($InputObject -is [System.Collections.IEnumerable] -and -not ($InputObject -is [string])) {
        $list = @()
        foreach ($i in $InputObject) { $list += , (ConvertTo-UEIHash $i) }
        return , $list
    }
    if ($InputObject -is [datetime]) {
        # PowerShell 7.0-7.4 auto-converts ISO strings to DateTime; restore a string with the US Eastern date.
        if ($InputObject.Kind -eq [DateTimeKind]::Unspecified) {
            if ($InputObject.TimeOfDay.Ticks -eq 0) { return $InputObject.ToString('yyyy-MM-dd', $script:Inv) }
            return $InputObject.ToString('yyyy-MM-ddTHH:mm:ss', $script:Inv)
        }
        $et = [System.TimeZoneInfo]::ConvertTimeFromUtc($InputObject.ToUniversalTime(), (Get-UEIEasternZone))
        return $et.ToString('yyyy-MM-ddTHH:mm:ss', $script:Inv) + ' ET'
    }
    return $InputObject
}

$script:JsonHasDateKind = (Get-Command ConvertFrom-Json).Parameters.ContainsKey('DateKind')
function ConvertFrom-UEIJsonText {
    param([string]$Text)
    if ($script:JsonHasDateKind) { return (ConvertTo-UEIHash (ConvertFrom-Json -InputObject $Text -DateKind String)) }
    return (ConvertTo-UEIHash ($Text | ConvertFrom-Json))
}

function Read-UEIJson {
    param([string]$Path, $Default = $null)
    if (Test-Path -LiteralPath $Path) {
        $t = [System.IO.File]::ReadAllText($Path)
        if ($t.Trim()) { return (ConvertFrom-UEIJsonText $t) }
    }
    return $Default
}

function Write-UEIJson {
    param([string]$Path, $Obj)
    $dir = Split-Path -Parent $Path
    if ($dir -and -not (Test-Path -LiteralPath $dir)) { New-Item -ItemType Directory -Force -Path $dir | Out-Null }
    $json = ConvertTo-Json -InputObject $Obj -Depth 40
    $tmp = "$Path.tmp"
    [System.IO.File]::WriteAllText($tmp, $json, $script:Utf8NoBom)
    Move-Item -Force -LiteralPath $tmp -Destination $Path
}

function Add-UEIJsonLine {
    param([string]$Path, $Obj)
    $dir = Split-Path -Parent $Path
    if ($dir -and -not (Test-Path -LiteralPath $dir)) { New-Item -ItemType Directory -Force -Path $dir | Out-Null }
    $line = (ConvertTo-Json -InputObject $Obj -Depth 40 -Compress) + "`n"
    [System.IO.File]::AppendAllText($Path, $line, $script:Utf8NoBom)
}

function Read-UEIJsonLines {
    param([string]$Path)
    $out = @()
    if (Test-Path -LiteralPath $Path) {
        foreach ($l in [System.IO.File]::ReadAllLines($Path)) {
            if ($l.Trim()) { $out += , (ConvertFrom-UEIJsonText $l) }
        }
    }
    return , $out
}

function ConvertTo-UEINumber {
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

function ConvertTo-UEIDate {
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

function Format-UEIDate { param($Date) if ($null -eq $Date) { return 'unavailable' } return ([datetime]$Date).ToString('yyyy-MM-dd', $script:Inv) }

function Format-UEIMoney {
    param($Value, [int]$Decimals = 2, [switch]$Signed)
    if ($null -eq $Value) { return 'unavailable' }
    $v = [double]$Value
    $abs = [string]::Format($script:Inv, "{0:N$Decimals}", [math]::Abs($v))
    if ($v -lt 0) { return "-`$$abs" }
    if ($Signed) { return "+`$$abs" }
    return "`$$abs"
}

function Format-UEIPct {
    param($Value, [int]$Decimals = 2, [switch]$Unsigned)
    if ($null -eq $Value) { return 'n/a' }
    $v = [double]$Value
    $s = [string]::Format($script:Inv, "{0:N$Decimals}", $v)
    if (-not $Unsigned -and $v -gt 0) { $s = "+$s" }
    return "$s%"
}

function Format-UEINum {
    param($Value, [int]$Decimals = 2)
    if ($null -eq $Value) { return 'unavailable' }
    return [string]::Format($script:Inv, "{0:N$Decimals}", [double]$Value)
}

function Get-UEISha256 {
    param([string]$Text)
    $sha = [System.Security.Cryptography.SHA256]::Create()
    try {
        $bytes = $sha.ComputeHash($script:Utf8NoBom.GetBytes($Text))
        return (($bytes | ForEach-Object { $_.ToString('x2') }) -join '')
    } finally { $sha.Dispose() }
}

function ConvertTo-UEICanonicalJson {
    # deterministic JSON (sorted keys) used for integrity hashing of original theses
    param($Obj)
    if ($null -eq $Obj) { return 'null' }
    if ($Obj -is [System.Collections.IDictionary]) {
        $parts = foreach ($k in (@($Obj.Keys) | Sort-Object)) { (ConvertTo-Json -InputObject ([string]$k) -Compress) + ':' + (ConvertTo-UEICanonicalJson $Obj[$k]) }
        return '{' + (@($parts) -join ',') + '}'
    }
    if ($Obj -is [System.Collections.IEnumerable] -and -not ($Obj -is [string])) {
        $parts = foreach ($i in $Obj) { ConvertTo-UEICanonicalJson $i }
        return '[' + (@($parts) -join ',') + ']'
    }
    if ($Obj -is [bool]) { if ($Obj) { return 'true' } else { return 'false' } }
    if ($Obj -is [double] -or $Obj -is [int] -or $Obj -is [long] -or $Obj -is [decimal]) { return ([double]$Obj).ToString('R', $script:Inv) }
    return (ConvertTo-Json -InputObject ([string]$Obj) -Compress)
}

# ---------------------------------------------------------------- configuration / paths
function Get-UEIDefaultConfig {
    return [ordered]@{
        schemaVersion        = 1
        reportTimeET         = '18:30'
        baseCurrency         = 'USD'
        broadBenchmarks      = @('SPY', 'QQQ')
        sectorBenchmarks     = [ordered]@{
            'Information Technology' = 'XLK'; 'Communication Services' = 'XLC'; 'Consumer Discretionary' = 'XLY'
            'Consumer Staples' = 'XLP'; 'Financials' = 'XLF'; 'Health Care' = 'XLV'; 'Industrials' = 'XLI'
            'Energy' = 'XLE'; 'Materials' = 'XLB'; 'Utilities' = 'XLU'; 'Real Estate' = 'XLRE'
        }
        alertThresholds      = [ordered]@{ dailyMovePct = 5; concentrationPct = 25; staleTradingDays = 1 }
        thesisTolerances     = [ordered]@{ metTolerancePct = 2; majorMissPct = 10; metTolerancePP = 0.5; majorMissPP = 2 }
        adHocMarketClosures  = @(@{ date = '2025-01-09'; name = 'National Day of Mourning (President Carter)' })
        externalAlertChannels = @()
        secUserAgent         = ''
    }
}

function Get-UEIDataDir {
    param([string]$DataDir)
    if ($DataDir) { return $DataDir }
    if ($env:UEI_DATA_DIR) { return $env:UEI_DATA_DIR }
    $home_ = $HOME
    if (-not $home_) { $home_ = $env:USERPROFILE }
    return (Join-Path $home_ '.us-equity-intelligence')
}

function Get-UEIConfig {
    param([string]$DataDir)
    $cfg = Get-UEIDefaultConfig
    $p = Join-Path (Get-UEIDataDir $DataDir) 'config.json'
    $user = Read-UEIJson $p $null
    if ($user) { foreach ($k in @($user.Keys)) { $cfg[$k] = $user[$k] } }
    return $cfg
}

function Initialize-UEIDataDir {
    param([string]$DataDir)
    $d = Get-UEIDataDir $DataDir
    foreach ($sub in @('', 'history', 'reports', 'bundles', 'earnings-reports', 'cache')) {
        $p = Join-Path $d $sub
        if (-not (Test-Path -LiteralPath $p)) { New-Item -ItemType Directory -Force -Path $p | Out-Null }
    }
    $files = [ordered]@{
        'config.json'   = (Get-UEIDefaultConfig)
        'portfolio.json' = [ordered]@{ schemaVersion = 1; baseCurrency = 'USD'; securities = [ordered]@{}; transactions = @() }
        'thesis.json'   = [ordered]@{ schemaVersion = 1; theses = [ordered]@{} }
        'earnings.json' = [ordered]@{ schemaVersion = 1; events = @() }
        'state.json'    = [ordered]@{ schemaVersion = 1; lastReportSession = $null; lastHolidayNotice = $null; onboardingComplete = $false }
    }
    foreach ($f in $files.Keys) {
        $p = Join-Path $d $f
        if (-not (Test-Path -LiteralPath $p)) { Write-UEIJson $p $files[$f] }
    }
    return $d
}

# ---------------------------------------------------------------- market calendar (NYSE)
function Get-UEIEasterSunday {
    param([int]$Year)
    $a = $Year % 19; $b = [math]::Floor($Year / 100); $c = $Year % 100
    $d = [math]::Floor($b / 4); $e = $b % 4; $f = [math]::Floor(($b + 8) / 25)
    $g = [math]::Floor(($b - $f + 1) / 3); $h = (19 * $a + $b - $d - $g + 15) % 30
    $i = [math]::Floor($c / 4); $k = $c % 4; $l = (32 + 2 * $e + 2 * $i - $h - $k) % 7
    $m = [math]::Floor(($a + 11 * $h + 22 * $l) / 451)
    $month = [math]::Floor(($h + $l - 7 * $m + 114) / 31); $day = (($h + $l - 7 * $m + 114) % 31) + 1
    return (New-Object DateTime $Year, $month, $day)
}

function Get-UEINthWeekday {
    param([int]$Year, [int]$Month, [System.DayOfWeek]$Day, [int]$N)  # N = -1 for last
    if ($N -gt 0) {
        $d = New-Object DateTime $Year, $Month, 1
        while ($d.DayOfWeek -ne $Day) { $d = $d.AddDays(1) }
        return $d.AddDays(7 * ($N - 1))
    }
    $d = (New-Object DateTime $Year, $Month, 1).AddMonths(1).AddDays(-1)
    while ($d.DayOfWeek -ne $Day) { $d = $d.AddDays(-1) }
    return $d
}

function Get-UEIObserved {
    param([datetime]$Date)
    if ($Date.DayOfWeek -eq 'Saturday') { return $Date.AddDays(-1) }
    if ($Date.DayOfWeek -eq 'Sunday') { return $Date.AddDays(1) }
    return $Date
}

$script:HolidayCache = @{}
function Get-UEIHolidays {
    # Full-day NYSE closures for a year. Rule-based; ad-hoc closures come from config.
    param([int]$Year, $Config)
    $key = "$Year"
    if (-not $script:HolidayCache.ContainsKey($key)) {
        $list = @()
        $ny = New-Object DateTime $Year, 1, 1
        if ($ny.DayOfWeek -ne 'Saturday') { $list += @{ date = (Get-UEIObserved $ny); name = "New Year's Day" } }  # NYSE does not close Dec 31 when Jan 1 is Saturday
        $list += @{ date = (Get-UEINthWeekday $Year 1 Monday 3); name = 'Martin Luther King Jr. Day' }
        $list += @{ date = (Get-UEINthWeekday $Year 2 Monday 3); name = "Washington's Birthday" }
        $list += @{ date = (Get-UEIEasterSunday $Year).AddDays(-2); name = 'Good Friday' }
        $list += @{ date = (Get-UEINthWeekday $Year 5 Monday -1); name = 'Memorial Day' }
        if ($Year -ge 2022) { $list += @{ date = (Get-UEIObserved (New-Object DateTime $Year, 6, 19)); name = 'Juneteenth National Independence Day' } }
        $list += @{ date = (Get-UEIObserved (New-Object DateTime $Year, 7, 4)); name = 'Independence Day' }
        $list += @{ date = (Get-UEINthWeekday $Year 9 Monday 1); name = 'Labor Day' }
        $list += @{ date = (Get-UEINthWeekday $Year 11 Thursday 4); name = 'Thanksgiving Day' }
        $list += @{ date = (Get-UEIObserved (New-Object DateTime $Year, 12, 25)); name = 'Christmas Day' }
        $script:HolidayCache[$key] = $list
    }
    $out = @($script:HolidayCache[$key])
    foreach ($c in @(Get-UEIProp $Config 'adHocMarketClosures' @())) {
        $cd = ConvertTo-UEIDate (Get-UEIProp $c 'date')
        if ($cd -and $cd.Year -eq $Year) { $out += @{ date = $cd; name = (Get-UEIProp $c 'name' 'Ad-hoc market closure') } }
    }
    return $out
}

function Get-UEIHolidayName {
    param([datetime]$Date, $Config)
    foreach ($h in (Get-UEIHolidays $Date.Year $Config)) { if (([datetime]$h.date).Date -eq $Date.Date) { return $h.name } }
    return $null
}

function Test-UEITradingDay {
    param([datetime]$Date, $Config)
    if ($Date.DayOfWeek -eq 'Saturday' -or $Date.DayOfWeek -eq 'Sunday') { return $false }
    return ($null -eq (Get-UEIHolidayName $Date $Config))
}

function Get-UEIEarlyClose {
    # Returns "13:00" for NYSE scheduled early-close days, else $null
    param([datetime]$Date, $Config)
    if (-not (Test-UEITradingDay $Date $Config)) { return $null }
    $y = $Date.Year
    $jul3 = New-Object DateTime $y, 7, 3
    if ($Date.Date -eq $jul3 -and $jul3.DayOfWeek -ge [DayOfWeek]::Monday -and $jul3.DayOfWeek -le [DayOfWeek]::Thursday) { return '13:00' }
    if ($Date.Date -eq (Get-UEINthWeekday $y 11 Thursday 4).AddDays(1)) { return '13:00' }
    $dec24 = New-Object DateTime $y, 12, 24
    if ($Date.Date -eq $dec24 -and $dec24.DayOfWeek -ge [DayOfWeek]::Monday -and $dec24.DayOfWeek -le [DayOfWeek]::Thursday) { return '13:00' }
    return $null
}

function Get-UEIPreviousTradingDay {
    param([datetime]$Date, $Config)
    $d = $Date.Date.AddDays(-1)
    while (-not (Test-UEITradingDay $d $Config)) { $d = $d.AddDays(-1) }
    return $d
}

function Get-UEINextTradingDay {
    param([datetime]$Date, $Config)
    $d = $Date.Date.AddDays(1)
    while (-not (Test-UEITradingDay $d $Config)) { $d = $d.AddDays(1) }
    return $d
}

function Get-UEIEasternZone {
    foreach ($id in @('America/New_York', 'Eastern Standard Time')) {
        try { return [System.TimeZoneInfo]::FindSystemTimeZoneById($id) } catch { }
    }
    throw 'Could not load the US Eastern time zone (America/New_York).'
}

function ConvertTo-UEIEastern {
    param([datetime]$Utc)
    $u = [datetime]::SpecifyKind($Utc, [DateTimeKind]::Utc)
    return [System.TimeZoneInfo]::ConvertTimeFromUtc($u, (Get-UEIEasternZone))
}

function Get-UEIRunDecision {
    <#
      Decides what a scheduled firing should do. The scheduler fires at both possible local times
      for 18:30 ET (DST and standard time); this gate keeps exactly one report per session.
      Returns: action = full-report | holiday-notice | skip
    #>
    param([datetime]$NowUtc = [datetime]::UtcNow, $State, $Config)
    $et = ConvertTo-UEIEastern $NowUtc
    $today = $et.Date
    $parts = ([string](Get-UEIProp $Config 'reportTimeET' '18:30')).Split(':')
    $cutoff = $today.AddHours([int]$parts[0]).AddMinutes([int]$parts[1])
    $last = ConvertTo-UEIDate (Get-UEIProp $State 'lastReportSession')
    $lastHol = ConvertTo-UEIDate (Get-UEIProp $State 'lastHolidayNotice')
    $tradingToday = Test-UEITradingDay $today $Config
    if ($tradingToday -and $et -ge $cutoff) { $target = $today } else { $target = Get-UEIPreviousTradingDay $today $Config }
    $nextSession = $today
    if (-not ($tradingToday -and $et -lt $cutoff)) { $nextSession = Get-UEINextTradingDay $today $Config }
    $res = [ordered]@{
        action = 'skip'; reason = ''; nowEt = $et.ToString('yyyy-MM-dd HH:mm', $script:Inv) + ' ET'
        etIsDst = (Get-UEIEasternZone).IsDaylightSavingTime($et)
        sessionDate = (Format-UEIDate $target); catchUp = $false; holiday = $null
        earlyClose = (Get-UEIEarlyClose $target $Config)
        nextReportDue = (Format-UEIDate $nextSession) + ' ' + (Get-UEIProp $Config 'reportTimeET' '18:30') + ' ET'
    }
    $holName = Get-UEIHolidayName $today $Config
    $isWeekend = ($today.DayOfWeek -eq 'Saturday' -or $today.DayOfWeek -eq 'Sunday')

    if ($null -eq $last) {
        if ($target -eq $today) { $res.action = 'full-report'; $res.reason = 'First scheduled report.'; return $res }
    } elseif ($target -gt $last) {
        $res.action = 'full-report'
        $res.catchUp = ($target -ne $today)
        if ($res.catchUp) { $res.reason = "Catch-up: session $(Format-UEIDate $target) was not reported (app closed or run missed)." }
        else { $res.reason = 'Regular post-close report.' }
        return $res
    }
    if ($holName -and -not $isWeekend -and $et -ge $cutoff -and ($null -eq $lastHol -or $lastHol -lt $today)) {
        $res.action = 'holiday-notice'; $res.holiday = $holName; $res.sessionDate = (Format-UEIDate $today)
        $res.reason = "US equity markets closed today ($holName)."
        return $res
    }
    if ($isWeekend) { $res.reason = 'Weekend - no US equity session.' }
    elseif ($holName) { $res.reason = "Market holiday ($holName); notice already issued or not yet due." }
    elseif ($tradingToday -and $et -lt $cutoff) { $res.reason = 'Today''s report is not due yet (before 18:30 ET).' }
    else { $res.reason = "Session $(Format-UEIDate $target) already reported." }
    $res.sessionDate = $null
    return $res
}

function Get-UEICronHint {
    <#
      The scheduler uses the machine's LOCAL time. 18:30 ET maps to different local times in US standard vs daylight
      time (and around other regions' own DST changes). Returns cron expressions that fire at every candidate local
      time; Get-UEIRunDecision then keeps exactly one report per session.
    #>
    param([string]$LocalZoneId, [string]$ReportTimeET = '18:30', [int]$Year = 2027)
    $local = $(if ($LocalZoneId) { [System.TimeZoneInfo]::FindSystemTimeZoneById($LocalZoneId) } else { [System.TimeZoneInfo]::Local })
    $et = Get-UEIEasternZone
    $parts = $ReportTimeET.Split(':')
    $slots = @{}
    # every Wednesday of the year covers both US and local DST regimes and their mismatch weeks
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
function Get-UEITickerAliases {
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

function ConvertTo-UEITicker {
    param([string]$Raw)
    $res = [ordered]@{ input = $Raw; ticker = $null; exchangeHint = $null; shareClass = $null; renamedFrom = $null; notes = @(); valid = $false }
    if (-not $Raw) { $res.notes += 'Empty ticker.'; return $res }
    $s = $Raw.Trim().ToUpper() -replace '^\$', ''
    if ($s -match '^(NASDAQ|NASDAQGS|NASDAQGM|NYSE|NYSEARCA|ARCA|AMEX|NYSEAMERICAN|NYSEMKT|BATS|CBOE|OTC|OTCMKTS)\s*[:\s]\s*(.+)$') {
        $res.exchangeHint = $Matches[1]; $s = $Matches[2].Trim()
    }
    $s = $s -replace '([.:\s])US$', ''
    if ($s -match '^([A-Z]{1,5})[.\-/ ]([A-Z])$') { $s = "$($Matches[1]).$($Matches[2])"; $res.shareClass = $Matches[2] }
    if ($s -notmatch '^[A-Z]{1,5}(\.[A-Z])?$') { $res.notes += "'$Raw' is not a valid US ticker format."; return $res }
    $aliases = Get-UEITickerAliases
    if ($aliases.ContainsKey($s)) {
        $a = $aliases[$s]
        if ($a.new) {
            $res.renamedFrom = $s
            $res.notes += "Ticker $s changed to $($a.new) effective $($a.effective) ($($a.note)). Using $($a.new)."
            $s = $a.new.ToUpper()
        } else {
            $res.notes += "Ticker $s is no longer listed: $($a.note). Needs recipient review."
            $res.ticker = $s; $res.valid = $false
            return $res
        }
    }
    if ($s -eq 'GOOGL') { $res.shareClass = 'A' } elseif ($s -eq 'GOOG') { $res.shareClass = 'C' }
    if ($s -eq 'GOOG' -or $s -eq 'GOOGL') { $res.notes += 'Alphabet: GOOGL = Class A (voting), GOOG = Class C (non-voting); kept as supplied.' }
    $res.ticker = $s; $res.valid = $true
    return $res
}

function Resolve-UEIIdentity {
    # Validates a ticker against a cached SEC company_tickers_exchange.json (see Update-UEISecCache).
    param([string]$Ticker, [string]$DataDir)
    $cache = Join-Path (Get-UEIDataDir $DataDir) 'cache\company_tickers_exchange.json'
    $res = [ordered]@{ ticker = $Ticker; verified = $false; name = $null; cik = $null; exchange = $null; currency = $null; note = '' }
    if (-not (Test-Path -LiteralPath $cache)) { $res.note = 'SEC ticker cache unavailable; identity not yet verified.'; return $res }
    $j = [System.IO.File]::ReadAllText($cache) | ConvertFrom-Json
    $secTicker = $Ticker.Replace('.', '-')
    foreach ($row in $j.data) {
        if ([string]$row[2] -eq $secTicker -or [string]$row[2] -eq $Ticker) {
            $res.verified = $true; $res.cik = [string]$row[0]; $res.name = [string]$row[1]; $res.exchange = [string]$row[3]
            if ($res.exchange -match '^(Nasdaq|NYSE|CBOE)$') { $res.currency = 'USD' } else { $res.note = 'Not a major US exchange listing (OTC/other); confirm currency and listing.' }
            return $res
        }
    }
    $res.note = 'Ticker not found in SEC registrant list (may be an ETF, foreign issuer, renamed or delisted).'
    return $res
}

# ---------------------------------------------------------------- portfolio register
function Get-UEIRegister { param([string]$DataDir) return (Read-UEIJson (Join-Path (Get-UEIDataDir $DataDir) 'portfolio.json') ([ordered]@{ schemaVersion = 1; baseCurrency = 'USD'; securities = [ordered]@{}; transactions = @() })) }
function Save-UEIRegister { param($Register, [string]$DataDir) Write-UEIJson (Join-Path (Get-UEIDataDir $DataDir) 'portfolio.json') $Register }

function Add-UEISecurity {
    param($Register, [string]$Ticker, [string]$Name, [string]$Sector, [string]$Exchange, [string]$Currency = 'USD', [string]$RenamedFrom, [string]$ShareClass)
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

function Add-UEITransaction {
    <#
      Types: SNAPSHOT (position as supplied: qty/avg cost may be null), BUY, SELL, SPLIT (ratio), DIVIDEND (amountPerShare), WATCH (ticker only)
      Values not supplied must be passed as $null - never invent them.
    #>
    param($Register, [string]$Ticker, [ValidateSet('SNAPSHOT', 'BUY', 'SELL', 'SPLIT', 'DIVIDEND', 'WATCH', 'RENAME')][string]$Type,
        [string]$Date, $Quantity = $null, $Price = $null, [string]$PurchaseDate, $WeightPct = $null, $Ratio = $null, $AmountPerShare = $null,
        [string]$Source = 'recipient-supplied', [string]$Note, [bool]$Verified = $false, [string]$NewTicker)
    $dateParsed = ConvertTo-UEIDate $Date
    if (-not $dateParsed) { $dateParsed = (Get-Date).Date }
    $key = "$Type|$Ticker|$(Format-UEIDate $dateParsed)"
    if ($Type -eq 'SPLIT' -or $Type -eq 'DIVIDEND') {
        foreach ($t in @($Register.transactions)) { if ($t.key -eq $key) { return $null } }  # idempotent corporate actions
    }
    $seq = @($Register.transactions).Count + 1
    $txn = [ordered]@{
        id = "T$seq"; key = $key; ticker = $Ticker; type = $Type; date = (Format-UEIDate $dateParsed)
        quantity = (ConvertTo-UEINumber $Quantity); price = (ConvertTo-UEINumber $Price)
        purchaseDate = $(if ($PurchaseDate) { Format-UEIDate (ConvertTo-UEIDate $PurchaseDate) } else { $null })
        weightPct = (ConvertTo-UEINumber $WeightPct); ratio = (ConvertTo-UEINumber $Ratio); amountPerShare = (ConvertTo-UEINumber $AmountPerShare)
        newTicker = $NewTicker; verified = $Verified; source = $Source; note = $Note; enteredAt = (Get-Date).ToUniversalTime().ToString('o')
    }
    $Register.transactions = @($Register.transactions) + $txn
    return $txn
}

function Get-UEIPositions {
    # Folds the transaction log into current positions. Unknown values stay $null.
    param($Register)
    $pos = [ordered]@{}
    $txns = @($Register.transactions) | Sort-Object @{ Expression = { $_.date } }, @{ Expression = { [int]($_.id.Substring(1)) } }
    foreach ($t in $txns) {
        $tk = $t.ticker
        if ($t.type -eq 'RENAME') {
            if ($pos.Contains($tk)) { $p = $pos[$tk]; $pos.Remove($tk); $p.ticker = $t.newTicker; $p.notes += "Renamed from $tk on $($t.date)."; $pos[$t.newTicker] = $p }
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
                    $p.splitsApplied += "$($t.ratio)-for-1 on $($t.date)"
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
function Read-UEIXlsx {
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
$script:IgnoredColumns = @('marketprice', 'price', 'lastprice', 'currentprice', 'currentvalue', 'marketvalue', 'totalpnl', 'pnl', 'gain', 'return', 'dayschange', 'change')

function ConvertFrom-UEITable {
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

function Import-UEIHoldings {
    <#
      Imports CSV/TSV/XLSX/JSON into the register as SNAPSHOT transactions (or WATCH when only a ticker is supplied).
      Thesis/target/risk columns go to the thesis register as the ORIGINAL thesis (only if none exists).
    #>
    param([string]$Path, [string]$DataDir, [string]$AsOf, [string]$Source)
    $ext = [System.IO.Path]::GetExtension($Path).ToLower()
    switch ($ext) {
        '.xlsx' { $rows = Read-UEIXlsx $Path }
        '.tsv' { $rows = @(Import-Csv -LiteralPath $Path -Delimiter "`t" | ForEach-Object { ConvertTo-UEIHash $_ }) }
        '.json' { $rows = @((Read-UEIJson $Path @())) }
        default { $rows = @(Import-Csv -LiteralPath $Path | ForEach-Object { ConvertTo-UEIHash $_ }) }
    }
    if (-not $Source) { $Source = "recipient-supplied file: $([System.IO.Path]::GetFileName($Path))" }
    return (Import-UEIRecords -Records $rows -DataDir $DataDir -AsOf $AsOf -Source $Source)
}

function Import-UEIRecords {
    param($Records, [string]$DataDir, [string]$AsOf, [string]$Source = 'recipient-supplied')
    $mapped = ConvertFrom-UEITable $Records
    $reg = Get-UEIRegister $DataDir
    $thesisStore = Get-UEIThesisStore $DataDir
    if (-not $AsOf) { $AsOf = Format-UEIDate (Get-Date) }
    $summary = [ordered]@{ imported = @(); needsTicker = @(); warnings = @($mapped.warnings); thesesRecorded = @() }
    foreach ($r in $mapped.records) {
        $rawT = [string](Get-UEIProp $r 'ticker' '')
        if (-not $rawT) { $summary.needsTicker += [string](Get-UEIProp $r 'name'); continue }
        $n = ConvertTo-UEITicker $rawT
        $summary.warnings += $n.notes
        if (-not $n.valid) { $summary.needsTicker += $rawT; continue }
        Add-UEISecurity -Register $reg -Ticker $n.ticker -Name ([string](Get-UEIProp $r 'name' '')) -Sector ([string](Get-UEIProp $r 'sector' '')) -RenamedFrom $n.renamedFrom -ShareClass $n.shareClass -Exchange $n.exchangeHint | Out-Null
        $qty = ConvertTo-UEINumber (Get-UEIProp $r 'quantity')
        $avg = ConvertTo-UEINumber (Get-UEIProp $r 'avgCost')
        $inv = ConvertTo-UEINumber (Get-UEIProp $r 'invested')
        $note = $null
        if ($null -eq $avg -and $null -ne $inv -and $null -ne $qty -and $qty -gt 0) { $avg = $inv / $qty; $note = 'Average cost derived from supplied invested amount / quantity.' }
        $w = ConvertTo-UEINumber (Get-UEIProp $r 'weightPct')
        $pd = [string](Get-UEIProp $r 'purchaseDate' '')
        if ($null -eq $qty -and $null -eq $avg -and $null -eq $w) {
            Add-UEITransaction -Register $reg -Ticker $n.ticker -Type WATCH -Date $AsOf -Source $Source | Out-Null
        } else {
            Add-UEITransaction -Register $reg -Ticker $n.ticker -Type SNAPSHOT -Date $AsOf -Quantity $qty -Price $avg -PurchaseDate $pd -WeightPct $w -Source $Source -Note $note | Out-Null
        }
        $summary.imported += $n.ticker
        $th = [string](Get-UEIProp $r 'thesis' '')
        $tp = ConvertTo-UEINumber (Get-UEIProp $r 'targetPrice')
        $hz = [string](Get-UEIProp $r 'horizon' '')
        $rk = [string](Get-UEIProp $r 'risks' '')
        $ct = [string](Get-UEIProp $r 'catalysts' '')
        if ($th -or $null -ne $tp -or $hz -or $rk -or $ct) {
            $entry = Get-UEIThesisEntry $thesisStore $n.ticker
            if (-not $entry.original) {
                $o = [ordered]@{ statement = $(if ($th) { $th } else { $null }); sourceDate = $AsOf; source = $Source; targetPrice = $tp
                    horizon = $(if ($hz) { $hz } else { $null }); risks = @(if ($rk) { $rk -split '\s*;\s*' }); catalysts = @(if ($ct) { $ct -split '\s*;\s*' }); forecasts = @(); invalidationCriteria = @() }
                Set-UEIOriginalThesis -Store $thesisStore -Ticker $n.ticker -Thesis $o | Out-Null
                $summary.thesesRecorded += $n.ticker
            }
        }
    }
    Save-UEIRegister $reg $DataDir
    Save-UEIThesisStore $thesisStore $DataDir
    return $summary
}

# ---------------------------------------------------------------- thesis register (original immutable, revisions append-only)
function Get-UEIThesisStore { param([string]$DataDir) return (Read-UEIJson (Join-Path (Get-UEIDataDir $DataDir) 'thesis.json') ([ordered]@{ schemaVersion = 1; theses = [ordered]@{} })) }
function Save-UEIThesisStore { param($Store, [string]$DataDir) Write-UEIJson (Join-Path (Get-UEIDataDir $DataDir) 'thesis.json') $Store }

function Get-UEIThesisEntry {
    param($Store, [string]$Ticker)
    if (-not $Store.theses) { $Store.theses = [ordered]@{} }
    if (-not $Store.theses.Contains($Ticker)) { $Store.theses[$Ticker] = [ordered]@{ original = $null; revisions = @(); draftFramework = $null } }
    return $Store.theses[$Ticker]
}

function Set-UEIOriginalThesis {
    param($Store, [string]$Ticker, $Thesis)
    $e = Get-UEIThesisEntry $Store $Ticker
    if ($e.original) { throw "Original thesis for $Ticker already recorded on $($e.original.recordedAt) and is immutable. Use Add-UEIThesisRevision." }
    $o = ConvertTo-UEIHash $Thesis
    if (-not $o.Contains('forecasts')) { $o.forecasts = @() }
    if (-not $o.Contains('invalidationCriteria')) { $o.invalidationCriteria = @() }
    $o.origin = 'recipient'
    $o.recordedAt = (Get-Date).ToUniversalTime().ToString('o')
    $o.integrity = Get-UEISha256 (ConvertTo-UEICanonicalJson $o)
    $e.original = $o
    $e.draftFramework = $null
    return $e
}

function Test-UEIThesisIntegrity {
    param($Entry)
    if (-not $Entry.original) { return $true }
    $copy = [ordered]@{}
    foreach ($k in @($Entry.original.Keys)) { if ($k -ne 'integrity') { $copy[$k] = $Entry.original[$k] } }
    return ((Get-UEISha256 (ConvertTo-UEICanonicalJson $copy)) -eq $Entry.original.integrity)
}

function Add-UEIThesisRevision {
    param($Store, [string]$Ticker, $Changes, [string]$Reason, [string]$SourceDate)
    $e = Get-UEIThesisEntry $Store $Ticker
    $rev = [ordered]@{ revisedAt = (Get-Date).ToUniversalTime().ToString('o'); sourceDate = $(if ($SourceDate) { $SourceDate } else { Format-UEIDate (Get-Date) }); reason = $Reason; changes = (ConvertTo-UEIHash $Changes) }
    $e.revisions = @($e.revisions) + $rev
    return $e
}

function Get-UEILatestForecasts {
    # Original forecasts overlaid with any revised forecasts (matched by metric+period). Each row keeps its provenance.
    param($Entry)
    $map = [ordered]@{}
    if ($Entry.original) { foreach ($f in @($Entry.original.forecasts)) { if ($f) { $f2 = ConvertTo-UEIHash $f; $f2.provenance = 'original'; $map["$($f.metric)|$($f.period)"] = $f2 } } }
    foreach ($r in @($Entry.revisions)) {
        if (-not $r) { continue }
        foreach ($f in @(Get-UEIProp $r.changes 'forecasts' @())) {
            if (-not $f) { continue }
            $f2 = ConvertTo-UEIHash $f; $f2.provenance = "revision $($r.sourceDate)"
            if (-not $f2.Contains('sourceDate')) { $f2.sourceDate = $r.sourceDate }
            $map["$($f.metric)|$($f.period)"] = $f2
        }
    }
    return , @($map.Values)
}

Export-ModuleMember -Function *-UEI*
