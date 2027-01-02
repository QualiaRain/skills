#Requires -Version 5.1
# Read-only system health sweep. Writes one redacted text file per section into $OutDir, plus
# _index.txt listing each section with its line count and runtime.
#
# Read-only and unelevated by design: nothing is changed or deleted, and no elevation is requested.
#
# Redaction happens BEFORE a section file is written, in two layers:
#   1. Always on (no setup): the user-profile path, the user name, the computer name and the domain
#      name are replaced with %USERPROFILE% / [USER] / [HOST] / [DOMAIN]. So is a password or token that a
#      name gives away (--token x, /password:x, api_key=x), or the account in a URL, with [SECRET].
#   2. Optional: extra private folders and drives, from -RedactDirs and/or a JSON config file
#      (-RedactConfig, default ~/.claude/hooks/private_paths.json):
#        { "fenced_dirs": ["C:/Users/me/Private", "D:/Clients"], "fenced_drives": ["X:"] }
#      Each fenced path is replaced with [FENCED], and any other path is cut at a folder with the name of a
#      fenced one; a fenced drive letter is also excluded from volume queries. If the config file EXISTS but
#      cannot be parsed or has neither key, the sweep refuses to run (you asked for redaction it cannot
#      apply). If it does not exist, layer 1 alone applies.
#
# Usage:
#   collect.ps1 -OutDir <scratchpad>\diag
#   collect.ps1 -OutDir <dir> -Sections 05_events_hardware_stability,09_gpu
#   collect.ps1 -OutDir <dir> -RedactDirs 'C:/Users/me/Clients','D:/Private'
# Not positional: the second half of a folder name that was not quoted would be taken for -RedactConfig.
[CmdletBinding(PositionalBinding = $false)]
param([string]$OutDir, [string[]]$Sections, [string[]]$RedactDirs, [string]$RedactConfig)
$ErrorActionPreference = 'Continue'
$ProgressPreference = 'SilentlyContinue'

# ---------------- redaction ----------------
# The redaction logic lives in functions, above the dot-source guard below, so the Pester tests in
# tests/powershell can exercise it with made-up names without running a sweep.
function Read-RedactionConfig([string]$Path) {
    $cfg = $null
    if (Test-Path -LiteralPath $Path) {
        # FAIL CLOSED: a config that exists but cannot be read means redaction was wanted and cannot be applied.
        try { $cfg = Get-Content -LiteralPath $Path -Raw -Encoding UTF8 -ErrorAction Stop | ConvertFrom-Json -ErrorAction Stop }
        catch { throw "Redaction config '$Path' exists but could not be parsed - refusing to run a sweep without the redaction you configured." }
        # An empty file, null, a bare list or a misspelt key all parse, and would fence nothing.
        if ($cfg -isnot [System.Management.Automation.PSCustomObject] -or -not ($cfg.PSObject.Properties['fenced_dirs'] -or $cfg.PSObject.Properties['fenced_drives'])) {
            throw "Redaction config '$Path' has neither fenced_dirs nor fenced_drives - refusing to run a sweep without the redaction you configured."
        }
        # Nor may a good key hide a misspelt one. Other keys can belong to a hook that reads the same file.
        $typo = @($cfg.PSObject.Properties.Name | Where-Object { $_ -like '*fenc*' -and $_ -notin 'fenced_dirs', 'fenced_drives' })
        if ($typo) { throw "Redaction config '$Path' has the key '$($typo[0])', and only fenced_dirs and fenced_drives are read - refusing to run a sweep without the redaction you configured." }
    }
    return $cfg
}
# Called once the rules exist, so the config path (it sits in the profile) is printed redacted. The
# counts show a folder that did not arrive, and NOT FOUND one whose name may hide nothing.
function Write-RedactionBanner([string]$Path, $Config, [string[]]$RedactDirs, [hashtable]$Rules) {
    $shown = Redact $Path $Rules
    $extra = ''
    if ($RedactDirs) { $extra += " + $(@($RedactDirs).Count) folder(s) from -RedactDirs" }
    if ($Config) { $extra += " + $(@($Config.fenced_dirs | Where-Object { $_ }).Count) folder(s) and $(@($Config.fenced_drives | Where-Object { $_ }).Count) drive(s) from $shown" }
    if ($Rules.NotFound) { $extra += ". NOT FOUND: $($Rules.NotFound) of these folders. Compare the name with Explorer: one that is written differently hides nothing. Ignore this if the folder is gone, its drive is not connected or this account may not open it." }
    if ($extra) { Write-Host "Redaction: built-in (profile path, user, host, domain)$extra" }
    else { Write-Host "Redaction: built-in only (profile path, user, host, domain). Add private folders with -RedactDirs or a config file at $shown." }
}
# 'pwsh -File' passes a,b as ONE string (quotes included when typed in a PowerShell host), so split it
# here. With -Paths a comma splits only where a new path starts: 'D:/Smith, Jones and Co' is one folder, and
# so is D:/Smith,%20Jones: %20, or %C3 with another byte behind it, begins no %VARIABLE%.
function Expand-ListArg([string[]]$Value, [switch]$Paths) {
    $separator = if ($Paths) { ',(?=\s*[''"]?(?:[A-Za-z]:|[~$\\/]|%(?![2-7][0-9A-Fa-f]|[C-Fc-f][0-9A-Fa-f]%[89ABab][0-9A-Fa-f])))' } else { ',' }
    $Value | Where-Object { $_ } | ForEach-Object { $_ -csplit $separator } | ForEach-Object { $_.Trim().Trim("'", '"').Trim() } | Where-Object { $_ }
}
# The path as Windows has it: without \..\, or a dot or space at its end. Windows gives a long name an 8.3 name
# too (C:\PROGRA~1), which TEMP, services and crash messages show. If that exists, this gives the long one.
function Get-LongPath([string]$Path) {
    if ($Path -cmatch '^(?:[A-Za-z]:|[\\/])[\\/]') { try { return [IO.Path]::GetFullPath($Path) } catch { } }
    $Path
}
# A name as a pattern. In a URL any character but a letter or digit can be %XX (%C3%BC for an accented letter, %20
# or + for a space). A command line may have a backslash before a space, and an apostrophe twice. Turkish has two
# letters i, and on a Turkish system I is the capital of the other one, so all four count as one here. That is also
# why paths are compared with -cmatch or CultureInvariant: there [A-Za-z] can miss I when case is ignored.
# Character codes, because PowerShell 7 holds the wide space of Japanese input and others for equal to ' '.
function Get-NamePattern([string]$Name) {
    [regex]::Replace($Name, '[\ud800-\udbff][\udc00-\udfff]|[^A-HJ-Za-hj-z0-9]', {
        param($m)
        $plain = switch ([int]$m.Value[0]) { 32 { '\\? |\+' } 39 { "'{1,2}" } { $_ -in 73, 105, 304, 305 } { '[iI\u0130\u0131]' } default { [regex]::Escape($m.Value) } }
        $encoded = ([Text.Encoding]::UTF8.GetBytes($m.Value) | ForEach-Object { '%{0:X2}' -f $_ }) -join ''
        "(?:$plain|$encoded)"
    })
}
# The parts of a folder's path as patterns. Each part of an existing path on a drive matches by both names.
# This asks Windows for the folder's own names, never for what is in it. A share is not asked: one that is
# offline would hold up the sweep.
function Get-PathPart([string]$Path) {
    $fso = try { New-Object -ComObject Scripting.FileSystemObject } catch { $null }
    $parent = ''
    foreach ($part in ($Path -split '[\\/]+' | Where-Object { $_ })) {
        $parent += "$part\"
        $name = Get-NamePattern $part
        $short = ''
        # Nothing exists below a folder that does not, so ask no further: on a dead network drive each question takes seconds.
        if ($fso) { try { $short = $fso.GetFolder($parent).ShortName } catch { $fso = $null } }
        if ($short -and $short -ne $part) { '(?:' + $name + '|' + (Get-NamePattern $short) + ')' } else { $name }
    }
}
# Variables that stand for the folder or drive (D:/Tax, X:) or a place in it, and so do not show its name:
# %OneDrive%\x when all of OneDrive is fenced. Tasks and startup entries keep them as they are.
function Get-VariablePattern([string]$Path) {
    $variables = [Environment]::GetEnvironmentVariables()
    $variables['HOMEPATH'] = "$env:HOMEDRIVE$env:HOMEPATH"  # it has no drive of its own
    $variables['HOME'] = $HOME
    foreach ($v in $variables.GetEnumerator()) {
        if ("$(Get-LongPath $v.Value)/".Replace('\', '/').StartsWith("$Path/", 'OrdinalIgnoreCase')) {
            '[%$]\{?(?:env:)?' + (Get-NamePattern $v.Key) + '(?!\w)[%}]?'
        }
    }
}
function New-RedactionRules {
    param($Config, [string[]]$RedactDirs, [string]$HomeDir = $HOME, [string]$UserProfile = $env:USERPROFILE,
        [string]$UserName = $env:USERNAME, [string]$ComputerName = $env:COMPUTERNAME, [string]$UserDomain = $env:USERDOMAIN)
    $cfg = $Config
    $fencedDirs = @()
    if ($cfg -and $cfg.fenced_dirs) { $fencedDirs += @($cfg.fenced_dirs) }
    if ($RedactDirs) { $fencedDirs += $RedactDirs }
    $notFound = 0
    $fencedDirs = @($fencedDirs | Where-Object { $_ -and "$_".Trim() } | ForEach-Object {
        $dir = [Environment]::ExpandEnvironmentVariables("$_".Trim()) -replace '^~(?=[\\/]|$)', ($HomeDir -replace '\\', '/')
        $dir = ((Get-LongPath $dir) -replace '\\', '/').TrimEnd('/')
        # None of these would match the folder it was meant to name: "D:\taxes" in JSON is D:<TAB>axes, a file
        # that is not UTF-8 gives U+FFFD for each accented letter, D:\taxes without quotes in Git Bash arrives
        # as D:taxes, a * stands for nothing here, nor does $env:X, nor %X% when X is not set. %20, %C3%BC
        # and the like in an encoded name are no %X%. And D:/a;E:/b is two folders.
        if ($_ -isnot [string] -or $_ -match '[\x00-\x1f\ufffd*?"<>|]' -or $dir -match '(?<!%[0-9a-f]{2})%(?!\d|[0-9a-f]{2}%[89ab][0-9a-f])\w+%|\$\{?env:' -or $dir -cnotmatch '^(?:[A-Za-z]:?$|[A-Za-z]:/[^:]*$|/.)') {
            throw "Redaction: the folder '$($_ -replace '[\x00-\x1f\ufffd]', '?')' is not a full path in plain text. Write D:/x, not D:\x, without a wildcard or a variable that is not set, and save the file as UTF-8 if it comes from the config - refusing to run."
        }
        # An accented letter can be stored as one character or as two, and both look the same.
        $same = @($dir; if ($dir -cmatch '[^\x00-\x7f]') { $dir.Normalize(), $dir.Normalize('FormD') | Where-Object { -not $_.Equals($dir) } })
        # A share is not asked: one that is offline would hold up the sweep.
        if ($dir -cmatch '^[A-Za-z]:/.' -and -not ($same | Where-Object { Test-Path -LiteralPath $_ -EA SilentlyContinue })) { $notFound++ }
        $same
    })
    $fencedDrives = @()
    if ($cfg -and $cfg.fenced_drives) { $fencedDrives += @($cfg.fenced_drives) }
    # A drive root is a fenced drive: as a folder pattern, 'D:/' would also match the end of 'Enabled:'.
    $fencedDrives += @($fencedDirs | Where-Object { $_ -cmatch '^[A-Za-z]:?/*$' })
    $fencedDirs = @($fencedDirs | Where-Object { $_ -cnotmatch '^[A-Za-z]:?/*$' })

    # The rest of a fenced path. Names hold spaces and apostrophes, so only a double quote, < > |, a tab,
    # a line end or two spaces (a table column) end it. Unquoted, it takes the text after it too. Defender
    # writes a file inside an archive as D:\mail.zip->plan.exe, so -> does not end it.
    $tail = '(?:->|[^\t\r\n "<>|])*(?: (?:->|[^\t\r\n "<>|])+)*'
    # A URL can have %5C or %2F for a slash, and a name can start right behind such a character.
    $slash = '(?:[\\/]|%5C|%2F)'
    # What makes a name part of a longer word. Not the letters of Japanese and Chinese, which have no spaces. Nor what is
    # left of a quote, a dash or a no-break space whose UTF-8 was read in another code page: Windows shows the curly
    # apostrophe in the name of an iPhone's hotspot as three characters, and the first is an accented a.
    $remains = '[\u00e2\u0101]\u20ac|[\u00d4\u0393]\u00c7'
    $wordLetter = "(?:(?<!$remains|\u252c)(?!$remains|[\u00c2\u0100][\u00a0-\u00bf])[A-Za-z0-9\u00c0-\u024f\u1e00-\u1eff])"
    $start = "(?:(?<!$wordLetter)|(?<=%[0-9a-f]{2}))"
    # What can come after a path: also typographic quotes, and the punctuation of Chinese and Japanese, which takes no space.
    $pathEnd = '[\s"''<>|:;,)\]}?*\u00ab\u00bb\u2018-\u201f\u2026\u2039\u203a\u3001\u3002\u3008-\u3011\uff01\uff08\uff09\uff0c\uff1a\uff1b\uff1f]'
    $patterns = New-Object System.Collections.Generic.List[string]
    # Bare folder names are DERIVED from the same config, never hard-coded here: a second copy of the
    # fenced list living in a script is exactly the drift this redaction exists to prevent.
    $leafNames = New-Object System.Collections.Generic.List[string]
    foreach ($d in $fencedDirs) {
        $parts = @(Get-PathPart $d)
        # This takes D:\Taxes too when D:/Tax is listed: better that than a folder left out by one letter.
        $patterns.Add('(?i)' + ($parts -join ($slash + '+')) + $tail)
        foreach ($p in Get-VariablePattern $d) { $patterns.Add('(?i)' + $p + $tail) }
        # A path can reach the folder in more ways than a list could hold (/mnt/d/Tax, %OneDrive%\Tax,
        # \Device\HarddiskVolume5\Tax, a backup in E:\old\Tax), so any path is cut at a folder of that name.
        # In path context only (after a slash or ->; before a slash, or where a path can end): a bare substring
        # match over-redacts ordinary words that equal a fenced folder name (e.g. a Private_MB column).
        $leaf = $parts[-1]
        if ($d -eq "$UserProfile".Replace('\', '/')) { $leaf = '(?:' + $leaf + '|%USERNAME%|\$\{?env:USERNAME\}?)' }  # the whole profile
        # Nor is the 2025 of 12/31/2025 such a folder. Numbers that go on as a path are no date: Backup 2024/2025/x.
        $notInDate = if ($d -match '/\d{1,4}$') { '(?<!(?<![\w\\/])(?:\d+/){1,2}(?=\d+(?:/\d+)?(?![-\w\\/]|\.\w)))' }
        $leafNames.Add('(?i)(?<=' + $slash + '|->)' + $notInDate + $leaf + '(?:' + $slash + $tail + '|(?=\.{0,3}(?:' + $pathEnd + '|$)))')
    }
    # Built-in layer: applied after the fenced paths (which may sit under the profile), longest value first.
    $profilePattern = if ($UserProfile) { '(?i)' + (@(Get-PathPart $UserProfile) -join ($slash + '+')) + "(?!$wordLetter)" }
    $builtin = New-Object System.Collections.Generic.List[object]
    # Longest first: a host named after its user (JOHN-DESKTOP) must become [HOST], not [USER]-DESKTOP.
    $namePairs = @(@($UserName, '[USER]'), @($ComputerName, '[HOST]'), @($UserDomain, '[DOMAIN]')) |
        Sort-Object -Property @{ Expression = { if ($_[0]) { $_[0].Length } else { 0 } }; Descending = $true }
    foreach ($pair in $namePairs) {
        # Bare names only when 3+ characters, so a two-letter user name does not shred ordinary words.
        if ($pair[0] -and $pair[0].Length -ge 3) {
            # Parenthesize the pattern: in PowerShell ',' binds tighter than '+', so @('a' + 'b', 'c')
            # is ONE string ('a' + ('b','c')), not a pattern/replacement pair, and redaction silently fails.
            $builtin.Add(@(('(?i)' + $start + (Get-NamePattern $pair[0]) + "(?!$wordLetter)"), $pair[1]))
        }
    }
    # In the command line of a service, task or startup entry: what follows a switch or a name= that is called so, and the
    # account in a URL. Others get past it, so SKILL.md has those lines read before the files are shared.
    $secret = '(?:(?<!PublicKey)token|password|passwd|pwd|passphrase|secret|(?:api|auth|access|account|secret|private|shared|license)[-_]?key|(?<!by|com)pass|(?<![a-z])pw)'
    # The first kind of value is one in parentheses: -Password (ConvertTo-SecureString 'x' -AsPlainText -Force).
    $value = '(?:\((?:[^()"''\r\n]|"[^"\r\n]*"|''[^''\r\n]*''|\([^()\r\n]*\))*\)?[^\s"]*|"[^"\r\n]*"?|''[^''\r\n]*''|[^\s"]+)'
    # (?=[: ]) stands before the lookbehind because that one reads back to the start of the word, once for each name in it.
    $builtin.Add(@(('(?i)(' + $secret + '(?:=|(?=[: ])(?<=(?<![^\s"''])(?:--?|/)[\w.-]*)(?::| +))|Bearer +)' + $value), '$1[SECRET]'))
    $builtin.Add(@('(?<=://)[^\s/?#"''<>|]+@', '[SECRET]@'))
    $excludedLetters = @()
    foreach ($drv in $fencedDrives) {
        $letter = ([string]$drv).Trim().TrimEnd(':', '\', '/').ToUpperInvariant()
        if ($letter -cnotmatch '^[A-Z]$') { throw "Redaction config: fenced_drives entry '$drv' is not a drive letter such as 'X:' - refusing to run." }
        # Normalise to 'X:' so a bare 'X' cannot turn into a pattern that redacts every standalone letter X.
        $drv = $letter + ':'
        $excludedLetters += $letter
        # X:\, also behind a switch as in -oX:\, X%3A/ in a URL, X$\ in \\host\X$\, and /x/, /mnt/x/ or /cygdrive/x/ in
        # Git Bash, WSL and Cygwin.
        $drivePattern = '(?i)(?:' + $start + 'X(?:[:$]|%3A)|(?<!' + $wordLetter + ')/X(?=/)|(?<=[\s"''][-/][A-Za-z])X:|/(?:mnt|cygdrive)/X(?=/))'
        $patterns.Add($drivePattern.Replace('X', (Get-NamePattern $letter)) + $slash + $tail)
        $patterns.Add("(?i)(?<!$wordLetter)" + (Get-NamePattern $letter) + ':(?![A-Za-z0-9])')
        foreach ($p in Get-VariablePattern $drv) { $patterns.Add('(?i)' + $p + $tail) }
    }
    return @{ Patterns = $patterns; UserProfile = $profilePattern; LeafNames = $leafNames; Builtin = $builtin; ExcludedLetters = $excludedLetters; NotFound = $notFound }
}
# $Rules defaults to the script-level $redaction built in the main body below.
function Redact([string]$text, [hashtable]$Rules = $redaction) {
    if ([string]::IsNullOrEmpty($text)) { return $text }
    foreach ($p in $Rules.Patterns) { $text = [regex]::Replace($text, $p, '[FENCED]', 'CultureInvariant') }
    # Before the names, or a fenced folder called like the user (D:/me) would cut every path in the profile.
    if ($Rules.UserProfile) { $text = [regex]::Replace($text, $Rules.UserProfile, '%USERPROFILE%', 'CultureInvariant') }
    foreach ($p in $Rules.LeafNames) { $text = [regex]::Replace($text, $p, '[FENCED-NAME]', 'CultureInvariant') }
    foreach ($b in $Rules.Builtin) { $text = [regex]::Replace($text, $b[0], $b[1], 'CultureInvariant') }
    return $text
}
# Of the programs nvidia-smi lists, only the file name may stay, because the folder may not be recognised. The table
# cuts a long path from the left: ...vate\Acme plan\render.exe. And an accented letter may arrive as another one:
# NVIDIA documents these names as ANSI text, while PowerShell reads the code page of the console.
function Hide-CutPath([string]$Line) { $Line -creplace '(?:\.\.\.|[A-Za-z]:\\|\\\\).*\\', '...\' }
function Trunc([string]$s, [int]$n) {
    if (-not $s) { return '' }
    $s = Redact $s   # before the cut, or a name cut in half no longer matches; before line ends are collapsed
    $s = ($s -replace '\s+', ' ').Trim()
    if ($s.Length -gt $n) { return $s.Substring(0, $n) + '...' } else { return $s }
}

# -match does not take I for i on a Turkish system.
function Test-Match([string]$Text, [string]$Pattern) { [regex]::IsMatch($Text, $Pattern, 'IgnoreCase, CultureInvariant') }
# The culture of this system, but with one way to write dates and numbers: 01/02/2027 is two days, and Thai and Saudi
# systems count years by other calendars. All else stays, because there are reports of Get-WinEvent returning events
# without their text under a culture that is not the one of the system.
function Get-PlainCulture {
    $invariant = [Globalization.CultureInfo]::InvariantCulture
    $culture = [Globalization.CultureInfo]::CurrentCulture.Clone()
    $culture.NumberFormat = $invariant.NumberFormat.Clone()
    $culture.DateTimeFormat = $invariant.DateTimeFormat.Clone()
    $culture.DateTimeFormat.ShortDatePattern = 'yyyy-MM-dd'
    $culture
}
# Get-Counter knows a counter only by its name in the language of the system. The registry has all names by number,
# in English (009) and in that language, as one list: number, name, number, name.
function Get-LocalCounterPath([string[]]$Path) {
    $perflib = 'HKLM:\SOFTWARE\Microsoft\Windows NT\CurrentVersion\Perflib'
    $english = @((Get-ItemProperty "$perflib\009" -EA SilentlyContinue).Counter)
    $own = @((Get-ItemProperty "$perflib\CurrentLanguage" -EA SilentlyContinue).Counter)
    foreach ($p in $Path) {
        if ($p -notmatch '^\\([^\\(]+)(\([^)]*\))?\\(.+)$') { $p; continue }
        $object, $instance, $counter = $matches[1], $matches[2], $matches[3]
        $object, $counter = foreach ($name in $object, $counter) {
            $i = [array]::IndexOf($english, $name)
            $j = if ($i -gt 0) { [array]::IndexOf($own, $english[$i - 1]) } else { -1 }
            if ($j -ge 0 -and $own[$j + 1]) { $own[$j + 1] } else { $name }
        }
        "\$object$instance\$counter"
    }
}

function Section([string]$name, [scriptblock]$body) {
    if ($Sections -and ($name -notin $Sections)) { return }
    $file = Join-Path $OutDir ($name + '.txt')
    $sw = [Diagnostics.Stopwatch]::StartNew()
    # In a pipeline of its own: right in the try, a command that fails outright would end the whole section,
    # and some do so despite -ErrorAction. Now only a throw ends it, and what came before is kept.
    # Errors as plain text, because PowerShell 7 wraps them at the width of the console, and what is wrapped
    # or cut before it is redacted is no longer recognised. That is also why Out-String is so wide.
    $buf = New-Object System.Collections.Generic.List[object]
    $err = $null
    $ps = [powershell]::Create('CurrentRunspace').AddScript({
        param($body, $buf, $culture)
        [Threading.Thread]::CurrentThread.CurrentCulture = $culture  # set here: this pipeline starts with the one of the host
        & $body 2>&1 | ForEach-Object { if ($_ -is [Management.Automation.ErrorRecord]) { $buf.Add("ERROR: $_") } else { $buf.Add($_) } }
    }).AddArgument($body).AddArgument($buf).AddArgument((Get-PlainCulture))
    try { $null = $ps.Invoke() } catch { $err = $_.Exception.GetBaseException().Message } finally { $ps.Dispose() }
    # Without the blanks that fill up a table.
    $out = ($buf | Out-String -Width 4096 -Stream | ForEach-Object { $_.TrimEnd() + "`r`n" }) -join ''
    if ($err) { $out += "SECTION ERROR (this section stopped here): $err`n" }
    $out = Redact $out
    Set-Content -LiteralPath $file -Value $out -Encoding UTF8
    $lines = ($out -split "`n").Count
    $script:index.Add(('{0,-34} {1,6} lines {2,7} ms{3}' -f $name, $lines, $sw.ElapsedMilliseconds, $(if ($err) { '  SECTION ERROR' })))
}
# The values of a registry key without the five properties the registry provider adds to them.
function Get-RegistryValues($Item) {
    if ($null -eq $Item) { return }
    $Item.PSObject.Properties | Where-Object { $_.Name -notin 'PSPath', 'PSParentPath', 'PSChildName', 'PSDrive', 'PSProvider' }
}
$sectionNames = '00_system', '01_reliability', '02_events_system_errors', '03_events_warnings', '04_events_application_errors', '05_events_hardware_stability', '06_crash_dumps_wer', '07_storage', '08_memory_cpu_power', '09_gpu', '10_devices_drivers', '11_services_startup_tasks', '12_processes', '13_network', '14_security_updates', '15_installed_apps_recent', '16_display_session_misc'

# Dot-sourced (the Pester tests): stop here, with the functions above defined and nothing run.
if ($MyInvocation.InvocationName -eq '.') { return }

$Sections = Expand-ListArg $Sections
$RedactDirs = Expand-ListArg $RedactDirs -Paths
$unknown = @($Sections | Where-Object { $_ -and $_ -notin $sectionNames })
if ($unknown.Count) { throw "Unknown section '$($unknown -join "', '")'. Valid names: $($sectionNames -join ', ')" }

if (-not $OutDir) { $OutDir = Join-Path $env:TEMP ('pc-health-' + (Get-Date -Format 'yyyyMMdd-HHmmss')) }
New-Item -ItemType Directory -Force -Path $OutDir | Out-Null
if (-not $RedactConfig) { $RedactConfig = Join-Path $HOME '.claude\hooks\private_paths.json' }
$cfg = Read-RedactionConfig $RedactConfig
$redaction = New-RedactionRules -Config $cfg -RedactDirs $RedactDirs
Write-RedactionBanner -Path $RedactConfig -Config $cfg -RedactDirs $RedactDirs -Rules $redaction
$excludedLetters = $redaction.ExcludedLetters

$script:index = New-Object System.Collections.Generic.List[string]

$since7 = (Get-Date).AddDays(-7)
$since14 = (Get-Date).AddDays(-14)
$since30 = (Get-Date).AddDays(-30)

# ---------------- 00 system ----------------
Section '00_system' {
    $os = Get-CimInstance Win32_OperatingSystem
    $cs = Get-CimInstance Win32_ComputerSystem
    $bios = Get-CimInstance Win32_BIOS
    $bb = Get-CimInstance Win32_BaseBoard
    $cv = Get-ItemProperty 'HKLM:\SOFTWARE\Microsoft\Windows NT\CurrentVersion' -EA SilentlyContinue
    $isAdmin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
    "Now: $(Get-Date -Format 'yyyy-MM-dd HH:mm:ss zzz')   Collector elevated: $isAdmin   PS version: $($PSVersionTable.PSVersion)"
    "OS: $($os.Caption) $($os.Version) build $($os.BuildNumber).$($cv.UBR)  DisplayVersion: $($cv.DisplayVersion)  InstallDate: $('{0:yyyy-MM-dd HH:mm:ss}' -f $os.InstallDate)"
    "LastBoot: $('{0:yyyy-MM-dd HH:mm:ss}' -f $os.LastBootUpTime)  Uptime: $((Get-Date) - $os.LastBootUpTime)"
    "Model: $($cs.Manufacturer) $($cs.Model)  RAM: $([math]::Round($cs.TotalPhysicalMemory/1GB,1)) GB  HypervisorPresent: $($cs.HypervisorPresent)  AutomaticManagedPagefile: $($cs.AutomaticManagedPagefile)"
    "Board: $($bb.Manufacturer) $($bb.Product)  BIOS: $($bios.SMBIOSBIOSVersion) released $('{0:yyyy-MM-dd}' -f $bios.ReleaseDate)"
    "Workgroup/Domain: $($cs.Domain)  PartOfDomain: $($cs.PartOfDomain)"
    "FastStartup(HiberbootEnabled): $((Get-ItemProperty 'HKLM:\SYSTEM\CurrentControlSet\Control\Session Manager\Power' -EA SilentlyContinue).HiberbootEnabled)"
    "Pending reboot flags:"
    "  CBS RebootPending: $(Test-Path 'HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Component Based Servicing\RebootPending')"
    "  WU RebootRequired: $(Test-Path 'HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\WindowsUpdate\Auto Update\RebootRequired')"
    $pfr = (Get-ItemProperty 'HKLM:\SYSTEM\CurrentControlSet\Control\Session Manager' -Name PendingFileRenameOperations -EA SilentlyContinue).PendingFileRenameOperations
    "  PendingFileRenameOperations: $([bool]$pfr) (entries: $(@($pfr).Count))"
    $dg = Get-CimInstance -Namespace root\Microsoft\Windows\DeviceGuard -ClassName Win32_DeviceGuard -EA SilentlyContinue
    "VBS: status=$($dg.VirtualizationBasedSecurityStatus) (0 off,1 enabled-not-running,2 running)  SecurityServicesRunning=$($dg.SecurityServicesRunning -join ',') (1=CredGuard,2=HVCI/MemoryIntegrity)"
    "HAGS (HwSchMode, 2=on): $((Get-ItemProperty 'HKLM:\SYSTEM\CurrentControlSet\Control\GraphicsDrivers' -EA SilentlyContinue).HwSchMode)"
    "Activation:"; cscript //nologo C:\Windows\System32\slmgr.vbs /xpr 2>&1
    "Time zone: $(tzutil /g 2>&1)"
    "w32tm status:"; w32tm /query /status 2>&1
    "w32tm source: $(w32tm /query /source 2>&1)"
    "Environment: PROCESSOR_ARCHITECTURE=$env:PROCESSOR_ARCHITECTURE  NUMBER_OF_PROCESSORS=$env:NUMBER_OF_PROCESSORS"
}

# ---------------- 01 reliability ----------------
Section '01_reliability' {
    $m = Get-CimInstance Win32_ReliabilityStabilityMetrics -EA SilentlyContinue | Sort-Object TimeGenerated -Descending | Select-Object -First 30
    "Stability index (newest first, 10 = best, 1 = worst):"
    $m | ForEach-Object { "  {0:yyyy-MM-dd HH:mm}  {1}" -f $_.TimeGenerated, $_.SystemStabilityIndex }
    $r = @(Get-CimInstance Win32_ReliabilityRecords -EA SilentlyContinue | Where-Object { $_.TimeGenerated -gt $since30 })
    "Reliability records, 30d: $($r.Count)"
    "By source/event id (top 40):"
    $r | Group-Object SourceName, EventIdentifier | Sort-Object Count -Descending | Select-Object -First 40 | ForEach-Object { "  {0,4}  {1}" -f $_.Count, $_.Name }
    "Most recent 50 records:"
    $r | Sort-Object TimeGenerated -Descending | Select-Object -First 50 | ForEach-Object { "  {0:yyyy-MM-dd HH:mm}  {1,-42} {2,6}  {3}" -f $_.TimeGenerated, $_.SourceName, $_.EventIdentifier, (Trunc $_.Message 220) }
}

# ---------------- 02 system log errors ----------------
Section '02_events_system_errors' {
    "Log sizes / retention:"
    Get-WinEvent -ListLog System, Application, Security, 'Microsoft-Windows-Windows Defender/Operational' -EA SilentlyContinue | Select-Object LogName, RecordCount, @{n = 'SizeMB'; e = { [math]::Round($_.FileSize / 1MB, 1) } }, @{n = 'MaxMB'; e = { [math]::Round($_.MaximumSizeInBytes / 1MB, 1) } }, LastWriteTime, IsLogFull | Format-Table -AutoSize
    $oldest = Get-WinEvent -LogName System -Oldest -MaxEvents 1 -EA SilentlyContinue; "System log oldest record: {0:yyyy-MM-dd HH:mm:ss}" -f $oldest.TimeCreated
    $oldestA = Get-WinEvent -LogName Application -Oldest -MaxEvents 1 -EA SilentlyContinue; "Application log oldest record: {0:yyyy-MM-dd HH:mm:ss}" -f $oldestA.TimeCreated
    $ev = @(Get-WinEvent -FilterHashtable @{LogName = 'System'; Level = 1, 2; StartTime = $since14 } -EA SilentlyContinue)
    "Critical+Error System events, 14d: $($ev.Count)"
    "Per day:"
    $ev | Group-Object { $_.TimeCreated.ToString('yyyy-MM-dd') } | Sort-Object Name | ForEach-Object { "  {0}  {1}" -f $_.Name, $_.Count }
    "By provider/id (top 40):"
    $ev | Group-Object ProviderName, Id | Sort-Object Count -Descending | Select-Object -First 40 | ForEach-Object {
        $s = $_.Group | Sort-Object TimeCreated -Descending | Select-Object -First 1
        "  {0,5}  {1}  | last {2:yyyy-MM-dd HH:mm} | {3}" -f $_.Count, $_.Name, $s.TimeCreated, (Trunc $s.Message 240)
    }
    "Most recent 60 (newest first):"
    $ev | Sort-Object TimeCreated -Descending | Select-Object -First 60 | ForEach-Object { "  {0:yyyy-MM-dd HH:mm:ss}  L{1} {2,-45} {3,6}  {4}" -f $_.TimeCreated, $_.Level, $_.ProviderName, $_.Id, (Trunc $_.Message 200) }
}

# ---------------- 03 warnings ----------------
Section '03_events_warnings' {
    $ev = @(Get-WinEvent -FilterHashtable @{LogName = 'System'; Level = 3; StartTime = $since7 } -EA SilentlyContinue)
    "System warnings, 7d: $($ev.Count)"
    "Per day:"
    $ev | Group-Object { $_.TimeCreated.ToString('yyyy-MM-dd') } | Sort-Object Name | ForEach-Object { "  {0}  {1}" -f $_.Name, $_.Count }
    "By provider/id (top 40):"
    $ev | Group-Object ProviderName, Id | Sort-Object Count -Descending | Select-Object -First 40 | ForEach-Object {
        $s = $_.Group | Sort-Object TimeCreated -Descending | Select-Object -First 1
        "  {0,5}  {1}  | last {2:yyyy-MM-dd HH:mm} | {3}" -f $_.Count, $_.Name, $s.TimeCreated, (Trunc $s.Message 240)
    }
    $ea = @(Get-WinEvent -FilterHashtable @{LogName = 'Application'; Level = 3; StartTime = $since7 } -EA SilentlyContinue)
    "Application warnings, 7d: $($ea.Count)"
    "By provider/id (top 25):"
    $ea | Group-Object ProviderName, Id | Sort-Object Count -Descending | Select-Object -First 25 | ForEach-Object {
        $s = $_.Group | Sort-Object TimeCreated -Descending | Select-Object -First 1
        "  {0,5}  {1}  | last {2:yyyy-MM-dd HH:mm} | {3}" -f $_.Count, $_.Name, $s.TimeCreated, (Trunc $s.Message 200)
    }
}

# ---------------- 04 application errors ----------------
Section '04_events_application_errors' {
    $ev = @(Get-WinEvent -FilterHashtable @{LogName = 'Application'; Level = 1, 2; StartTime = $since14 } -EA SilentlyContinue)
    "Critical+Error Application events, 14d: $($ev.Count)"
    "Per day:"
    $ev | Group-Object { $_.TimeCreated.ToString('yyyy-MM-dd') } | Sort-Object Name | ForEach-Object { "  {0}  {1}" -f $_.Name, $_.Count }
    "By provider/id (top 40):"
    $ev | Group-Object ProviderName, Id | Sort-Object Count -Descending | Select-Object -First 40 | ForEach-Object {
        $s = $_.Group | Sort-Object TimeCreated -Descending | Select-Object -First 1
        "  {0,5}  {1}  | last {2:yyyy-MM-dd HH:mm} | {3}" -f $_.Count, $_.Name, $s.TimeCreated, (Trunc $s.Message 240)
    }
    "Faulting apps (Application Error 1000, 1005 / Application Hang 1002, 30d):"
    Get-WinEvent -FilterHashtable @{LogName = 'Application'; ProviderName = 'Application Error', 'Application Hang'; StartTime = $since30 } -EA SilentlyContinue | ForEach-Object {
        # From the data, because the message is in the language of the system. 1005 names the file it could not read first.
        $at = @{ 1000 = 0; 1002 = 0; 1005 = 1 }[[int]$_.Id]
        $app = if ($null -ne $at) { $_.Properties[$at].Value }
        if ($app) { $app } else { 'unknown' }
    } | Group-Object | Sort-Object Count -Descending | Select-Object -First 25 | ForEach-Object { "  {0,4}  {1}" -f $_.Count, $_.Name }
    "Most recent 50 (newest first):"
    $ev | Sort-Object TimeCreated -Descending | Select-Object -First 50 | ForEach-Object { "  {0:yyyy-MM-dd HH:mm:ss}  L{1} {2,-40} {3,6}  {4}" -f $_.TimeCreated, $_.Level, $_.ProviderName, $_.Id, (Trunc $_.Message 220) }
}

# ---------------- 05 targeted hardware / stability signals ----------------
Section '05_events_hardware_stability' {
    $checks = @(
        @{ L = 'System'; P = 'Microsoft-Windows-Kernel-Power'; I = @(41); N = 'Kernel-Power 41 = unexpected reboot / power loss / hard hang' },
        @{ L = 'System'; P = 'Microsoft-Windows-Kernel-Power'; I = @(42, 107, 109, 137, 142, 172, 187); N = 'Kernel-Power sleep/resume/shutdown related' },
        @{ L = 'System'; P = 'Microsoft-Windows-WER-SystemErrorReporting'; I = @(1001); N = 'BugCheck (BSOD) records' },
        @{ L = 'System'; P = 'EventLog'; I = @(6008); N = 'EventLog 6008 = previous shutdown was unexpected' },
        @{ L = 'System'; P = 'Microsoft-Windows-Kernel-Boot'; I = @(27); N = 'Kernel-Boot 27 boot type (0 cold, 1 fast startup, 2 resume from hibernate)' },
        @{ L = 'System'; P = 'Microsoft-Windows-WHEA-Logger'; I = $null; N = 'WHEA hardware errors (any id; 17/19 corrected, 18/20 uncorrected, 47 PCIe)' },
        @{ L = 'System'; P = 'disk'; I = $null; N = 'disk driver (7 bad block, 11 controller, 51 paging, 153 IO retried, 157 surprise removed)' },
        @{ L = 'System'; P = 'Ntfs'; I = $null; N = 'Ntfs' },
        @{ L = 'System'; P = 'Microsoft-Windows-Ntfs'; I = $null; N = 'Microsoft-Windows-Ntfs' },
        @{ L = 'System'; P = 'volmgr'; I = $null; N = 'volmgr' },
        @{ L = 'System'; P = 'stornvme'; I = $null; N = 'stornvme (129 = reset to device)' },
        @{ L = 'System'; P = 'storahci'; I = $null; N = 'storahci' },
        @{ L = 'System'; P = 'Display'; I = @(4101); N = 'Display 4101 = GPU driver TDR (display driver stopped responding and recovered)' },
        @{ L = 'System'; P = 'nvlddmkm'; I = $null; N = 'nvlddmkm NVIDIA kernel driver (Xid)' },
        @{ L = 'System'; P = 'Microsoft-Windows-Kernel-Processor-Power'; I = @(35, 37, 55); N = 'Kernel-Processor-Power (37 = firmware limited CPU speed / throttling)' },
        @{ L = 'System'; P = 'Microsoft-Windows-Kernel-PnP'; I = @(219, 411, 442); N = 'Kernel-PnP driver load / device failures' },
        @{ L = 'System'; P = 'Microsoft-Windows-DNS-Client'; I = @(1014); N = 'DNS-Client 1014 name resolution timeouts' },
        @{ L = 'System'; P = 'Microsoft-Windows-MemoryDiagnostics-Results'; I = $null; N = 'Windows Memory Diagnostic results' },
        @{ L = 'System'; P = 'Microsoft-Windows-Kernel-General'; I = @(1, 12, 13); N = 'Kernel-General (1 = system time changed, 12 boot, 13 shutdown)' },
        @{ L = 'System'; P = 'Microsoft-Windows-Time-Service'; I = $null; N = 'Time-Service' },
        @{ L = 'System'; P = 'Service Control Manager'; I = @(7000, 7001, 7009, 7011, 7022, 7023, 7024, 7026, 7031, 7034, 7043, 7045); N = 'Service Control Manager failures (7045 = new service installed)' },
        @{ L = 'System'; P = 'Microsoft-Windows-DistributedCOM'; I = @(10016, 10010, 10005); N = 'DistributedCOM (10016 is usually benign noise)' },
        @{ L = 'System'; P = 'Microsoft-Windows-Kernel-EventTracing'; I = $null; N = 'Kernel-EventTracing (session failures, usually benign)' },
        @{ L = 'System'; P = 'Microsoft-Windows-UserPnp'; I = @(20001, 20003); N = 'UserPnp device driver installs' },
        @{ L = 'System'; P = 'Microsoft-Windows-Hyper-V-VmSwitch'; I = $null; N = 'Hyper-V VmSwitch' },
        @{ L = 'System'; P = 'Microsoft-Windows-Kernel-IoTrace'; I = $null; N = 'Kernel-IoTrace' },
        @{ L = 'System'; P = 'Microsoft-Windows-Kernel-Tm'; I = $null; N = 'Kernel-Tm' },
        @{ L = 'System'; P = 'Microsoft-Windows-Kernel-Boot'; I = @(29, 30, 32); N = 'Kernel-Boot 29/30/32 (secure boot / boot manager)' },
        @{ L = 'System'; P = 'Microsoft-Windows-Kernel-Power'; I = @(105, 125, 130); N = 'Kernel-Power battery/thermal' },
        @{ L = 'Application'; P = 'Application Error'; I = @(1000); N = 'Application Error 1000 (app crashes)' },
        @{ L = 'Application'; P = 'Application Hang'; I = @(1002); N = 'Application Hang 1002' },
        @{ L = 'Application'; P = 'Windows Error Reporting'; I = @(1001); N = 'WER 1001 reports' },
        @{ L = 'Application'; P = 'Microsoft-Windows-Winlogon'; I = @(6000, 6003, 6005, 6006); N = 'Winlogon (slow logon subscribers)' },
        @{ L = 'Application'; P = 'ESENT'; I = @(455, 488, 489, 490, 508, 509, 510); N = 'ESENT database errors / slow IO' },
        @{ L = 'Application'; P = 'Microsoft-Windows-Search'; I = $null; N = 'Windows Search (indexer)' },
        @{ L = 'Application'; P = 'SecurityCenter'; I = $null; N = 'Security Center' },
        @{ L = 'Application'; P = 'VSS'; I = $null; N = 'VSS' },
        @{ L = 'Application'; P = 'Microsoft-Windows-Perflib'; I = $null; N = 'Perflib (perf counter provider) errors' },
        @{ L = 'Application'; P = 'Microsoft-Windows-RestartManager'; I = $null; N = 'RestartManager' },
        @{ L = 'Application'; P = 'Microsoft-Windows-Kernel-Power'; I = $null; N = 'Kernel-Power (Application log)' }
    )
    $script:qerrs = New-Object System.Collections.Generic.List[string]
    # FOOTGUN: a single bad Get-WinEvent -FilterHashtable query can abort this WHOLE scriptblock with
    # "The parameter is incorrect", even under -EA SilentlyContinue, silently losing every later check.
    # Every event query in this section goes through Q, which catches per-query and records the failure.
    function Q([hashtable]$fh) {
        try { return @(Get-WinEvent -FilterHashtable $fh -EA Stop) }
        catch { if ($_.FullyQualifiedErrorId -notlike 'NoMatchingEventsFound*') { $script:qerrs.Add(("{0} | {1}" -f (($fh.GetEnumerator() | ForEach-Object { "$($_.Key)=$($_.Value -join ',')" }) -join ' '), $_.Exception.Message)) }; return @() }
    }
    foreach ($c in $checks) {
        $fh = @{ LogName = $c.L; ProviderName = $c.P; StartTime = $since30 }
        if ($c.I) { $fh.Id = $c.I }
        $e = Q $fh
        "== {0} [{1}/{2}]: {3} in 30d" -f $c.N, $c.L, $c.P, $e.Count
        if ($e.Count -gt 0) {
            $e | Group-Object Id | Sort-Object Count -Descending | Select-Object -First 8 | ForEach-Object { "   id {0,6} x{1}" -f $_.Name, $_.Count }
            $e | Sort-Object TimeCreated -Descending | Select-Object -First 8 | ForEach-Object { "   {0:yyyy-MM-dd HH:mm:ss}  L{1} id {2,6}  {3}" -f $_.TimeCreated, $_.Level, $_.Id, (Trunc $_.Message 260) }
        }
    }
    "== Boot/shutdown timeline (30d, newest first, max 100):"
    $tl = @()
    $tl += Q @{LogName = 'System'; ProviderName = 'Microsoft-Windows-Kernel-General'; Id = 12, 13; StartTime = $since30 }
    $tl += Q @{LogName = 'System'; ProviderName = 'Microsoft-Windows-Kernel-Power'; Id = 41, 42, 107, 109; StartTime = $since30 }
    $tl += Q @{LogName = 'System'; ProviderName = 'EventLog'; Id = 6005, 6006, 6008; StartTime = $since30 }
    $tl += Q @{LogName = 'System'; ProviderName = 'Microsoft-Windows-Kernel-Boot'; Id = 27; StartTime = $since30 }
    $tl += Q @{LogName = 'System'; ProviderName = 'User32'; Id = 1074, 1076; StartTime = $since30 }
    $tl | Where-Object { $_ } | Sort-Object TimeCreated -Descending | Select-Object -First 100 | ForEach-Object { "   {0:yyyy-MM-dd HH:mm:ss}  {1,-40} id {2,5}  {3}" -f $_.TimeCreated, $_.ProviderName, $_.Id, (Trunc $_.Message 150) }
    "== SetDisplayConfig callers (System 'Display' id 4107 and Kernel-PnP monitor arrivals, 14d):"
    Q @{LogName = 'System'; ProviderName = 'Display'; StartTime = $since14 } | Sort-Object TimeCreated -Descending | Select-Object -First 40 | ForEach-Object { "   {0:yyyy-MM-dd HH:mm:ss}  id {1,5}  {2}" -f $_.TimeCreated, $_.Id, (Trunc $_.Message 200) }
    "== Query errors (if any):"
    $script:qerrs | ForEach-Object { "   $_" }
    "== Boot performance (Diagnostics-Performance id 100; may need admin):"
    try {
        Get-WinEvent -FilterHashtable @{LogName = 'Microsoft-Windows-Diagnostics-Performance/Operational'; Id = 100; StartTime = $since30 } -EA Stop | Select-Object -First 15 | ForEach-Object {
            $x = [xml]$_.ToXml()
            $bt = ($x.Event.EventData.Data | Where-Object { $_.Name -eq 'BootTime' }).'#text'
            $md = ($x.Event.EventData.Data | Where-Object { $_.Name -eq 'MainPathBootTime' }).'#text'
            $pb = ($x.Event.EventData.Data | Where-Object { $_.Name -eq 'BootPostBootTime' }).'#text'
            "   {0:yyyy-MM-dd HH:mm}  BootTime={1} ms  MainPath={2} ms  PostBoot={3} ms" -f $_.TimeCreated, $bt, $md, $pb
        }
    } catch { "   n/a: $($_.Exception.Message)" }
    "== Slow boot/shutdown/standby causes (Diagnostics-Performance non-100 ids, top by count):"
    try {
        Get-WinEvent -FilterHashtable @{LogName = 'Microsoft-Windows-Diagnostics-Performance/Operational'; StartTime = $since30 } -EA Stop | Where-Object { $_.Id -ne 100 } | Group-Object Id | Sort-Object Count -Descending | Select-Object -First 15 | ForEach-Object {
            $s = $_.Group | Sort-Object TimeCreated -Descending | Select-Object -First 1
            "   id {0,4} x{1}  last {2:yyyy-MM-dd}  {3}" -f $_.Name, $_.Count, $s.TimeCreated, (Trunc $s.Message 220)
        }
    } catch { "   n/a: $($_.Exception.Message)" }
}

# ---------------- 06 crash dumps / WER ----------------
Section '06_crash_dumps_wer' {
    foreach ($p in 'C:\Windows\Minidump', 'C:\Windows\MEMORY.DMP', 'C:\Windows\LiveKernelReports') {
        if (Test-Path $p) {
            "$p :"
            Get-ChildItem $p -Recurse -File -EA SilentlyContinue | Sort-Object LastWriteTime -Descending | Select-Object -First 20 | ForEach-Object { "   {0:yyyy-MM-dd HH:mm}  {1,12:N0} bytes  {2}" -f $_.LastWriteTime, $_.Length, $_.FullName }
        } else { "$p : absent" }
    }
    $cc = Get-ItemProperty 'HKLM:\SYSTEM\CurrentControlSet\Control\CrashControl' -EA SilentlyContinue
    "CrashControl: CrashDumpEnabled=$($cc.CrashDumpEnabled) (0 none,1 complete,2 kernel,3 small,7 automatic) AutoReboot=$($cc.AutoReboot) Overwrite=$($cc.Overwrite) DumpFile=$($cc.DumpFile) MinidumpDir=$($cc.MinidumpDir) AlwaysKeepMemoryDump=$($cc.AlwaysKeepMemoryDump)"
    $lad = [Environment]::GetFolderPath('LocalApplicationData')
    foreach ($p in 'C:\ProgramData\Microsoft\Windows\WER\ReportArchive', 'C:\ProgramData\Microsoft\Windows\WER\ReportQueue', (Join-Path $lad 'Microsoft\Windows\WER\ReportArchive'), (Join-Path $lad 'Microsoft\Windows\WER\ReportQueue')) {
        if (Test-Path $p) {
            $d = @(Get-ChildItem $p -Directory -EA SilentlyContinue)
            "$p : $($d.Count) reports"
            $d | Sort-Object LastWriteTime -Descending | Select-Object -First 25 | ForEach-Object { "   {0:yyyy-MM-dd HH:mm}  {1}" -f $_.LastWriteTime, $_.Name }
            "   by app (top 15): "
            $d | ForEach-Object { ($_.Name -split '_')[0..1] -join '_' } | Group-Object | Sort-Object Count -Descending | Select-Object -First 15 | ForEach-Object { "     {0,4}  {1}" -f $_.Count, $_.Name }
        } else { "$p : absent" }
    }
}

# ---------------- 07 storage ----------------
Section '07_storage' {
    "Physical disks:"
    Get-PhysicalDisk | Select-Object DeviceId, FriendlyName, MediaType, BusType, HealthStatus, OperationalStatus, @{n = 'SizeGB'; e = { [math]::Round($_.Size / 1GB) } }, FirmwareVersion, SerialNumber | Format-Table -AutoSize
    "Disks:"
    Get-Disk | Select-Object Number, FriendlyName, HealthStatus, OperationalStatus, PartitionStyle, @{n = 'SizeGB'; e = { [math]::Round($_.Size / 1GB) } }, BootFromDisk, IsSystem, IsBoot | Format-Table -AutoSize
    "Storage reliability counters (SMART-derived; may need admin):"
    Get-PhysicalDisk | ForEach-Object {
        $pd = $_
        try {
            $c = $pd | Get-StorageReliabilityCounter -EA Stop
            "  {0}: Temp={1}C TempMax={2}C Wear={3}% ReadErrTotal={4} ReadErrUncorr={5} WriteErrTotal={6} WriteErrUncorr={7} PowerOnHours={8} StartStop={9} ReadLatMax={10}ms WriteLatMax={11}ms FlushLatMax={12}ms" -f $pd.FriendlyName, $c.Temperature, $c.TemperatureMax, $c.Wear, $c.ReadErrorsTotal, $c.ReadErrorsUncorrected, $c.WriteErrorsTotal, $c.WriteErrorsUncorrected, $c.PowerOnHours, $c.StartStopCycleCount, $c.ReadLatencyMax, $c.WriteLatencyMax, $c.FlushLatencyMax
        } catch { "  {0}: n/a ({1})" -f $pd.FriendlyName, $_.Exception.Message }
    }
    "Volumes (fenced drive letter excluded by policy):"
    Get-Volume | Where-Object { $_.DriveLetter -and ([string]$_.DriveLetter).ToUpper() -notin $excludedLetters } | Select-Object DriveLetter, FileSystemLabel, FileSystem, DriveType, HealthStatus, OperationalStatus, @{n = 'SizeGB'; e = { [math]::Round($_.Size / 1GB, 1) } }, @{n = 'FreeGB'; e = { [math]::Round($_.SizeRemaining / 1GB, 1) } }, @{n = 'FreePct'; e = { if ($_.Size) { [math]::Round($_.SizeRemaining / $_.Size * 100) } } } | Format-Table -AutoSize
    "C: dirty bit:"; fsutil dirty query C: 2>&1
    "TRIM (DisableDeleteNotify 0 = TRIM on):"; fsutil behavior query DisableDeleteNotify 2>&1
    "Mapped network drives (without fenced ones):"; Get-SmbMapping -EA SilentlyContinue | Where-Object { (Redact $_.LocalPath) -notmatch '\[FENCED' } | Select-Object LocalPath, RemotePath, Status | Format-Table -AutoSize
    "SMB shares served by this PC (without those of fenced folders):"; Get-SmbShare -EA SilentlyContinue | Where-Object { (Redact $_.Path) -notmatch '\[FENCED' } | Select-Object Name, Path, Description | Format-Table -AutoSize
    "Pagefile usage:"; Get-CimInstance Win32_PageFileUsage | Select-Object Name, AllocatedBaseSize, CurrentUsage, PeakUsage | Format-Table -AutoSize
    "Pagefile settings:"; Get-CimInstance Win32_PageFileSetting -EA SilentlyContinue | Select-Object Name, InitialSize, MaximumSize | Format-Table -AutoSize
    "Shadow storage (may need admin):"; vssadmin list shadowstorage 2>&1 | Select-Object -First 30
    "Storage Sense: $((Get-ItemProperty 'HKCU:\Software\Microsoft\Windows\CurrentVersion\StorageSense\Parameters\StoragePolicy' -EA SilentlyContinue).'01')"
    "BitLocker (may need admin):"; try { Get-BitLockerVolume -EA Stop | Where-Object { ([string]$_.MountPoint).TrimEnd(':').ToUpper() -notin $excludedLetters } | Select-Object MountPoint, VolumeStatus, ProtectionStatus, EncryptionPercentage | Format-Table -AutoSize } catch { "  n/a: $($_.Exception.Message)" }
}

# ---------------- 08 memory / cpu / power ----------------
Section '08_memory_cpu_power' {
    $os = Get-CimInstance Win32_OperatingSystem
    "RAM: total {0:N1} GB, free {1:N1} GB ({2}% free); commit used {3:N1} GB of limit {4:N1} GB" -f ($os.TotalVisibleMemorySize / 1MB), ($os.FreePhysicalMemory / 1MB), [math]::Round($os.FreePhysicalMemory / $os.TotalVisibleMemorySize * 100), (($os.TotalVirtualMemorySize - $os.FreeVirtualMemory) / 1MB), ($os.TotalVirtualMemorySize / 1MB)
    "DIMMs:"
    Get-CimInstance Win32_PhysicalMemory | Select-Object BankLabel, DeviceLocator, @{n = 'GB'; e = { $_.Capacity / 1GB } }, Speed, ConfiguredClockSpeed, ConfiguredVoltage, Manufacturer, PartNumber | Format-Table -AutoSize
    "CPU:"
    Get-CimInstance Win32_Processor | Select-Object Name, NumberOfCores, NumberOfLogicalProcessors, MaxClockSpeed, CurrentClockSpeed, LoadPercentage, VirtualizationFirmwareEnabled | Format-List
    "Thermal zones (ACPI; often unsupported on desktops):"
    Get-CimInstance -Namespace root/wmi -ClassName MSAcpi_ThermalZoneTemperature -EA SilentlyContinue | ForEach-Object { "  {0}: {1:N1} C" -f $_.InstanceName, (($_.CurrentTemperature / 10) - 273.15) }
    "Perf counters (5 x 1s samples, averaged):"
    $ctr = '\Processor(_Total)\% Processor Time', '\Processor(_Total)\% Interrupt Time', '\Processor(_Total)\% DPC Time', '\Processor(_Total)\% Privileged Time', '\Processor Information(_Total)\% Processor Performance', '\System\Processor Queue Length', '\System\Context Switches/sec', '\Memory\Available MBytes', '\Memory\Pages/sec', '\Memory\Page Faults/sec', '\Memory\Committed Bytes', '\Memory\Pool Nonpaged Bytes', '\Memory\Pool Paged Bytes', '\Memory\Cache Bytes', '\Paging File(_Total)\% Usage', '\LogicalDisk(C:)\Avg. Disk Queue Length', '\LogicalDisk(C:)\% Disk Time', '\LogicalDisk(C:)\Avg. Disk sec/Read', '\LogicalDisk(C:)\Avg. Disk sec/Write', '\LogicalDisk(C:)\Disk Bytes/sec', '\Network Interface(*)\Bytes Total/sec'
    $ctr = Get-LocalCounterPath $ctr
    $s = Get-Counter -Counter $ctr -SampleInterval 1 -MaxSamples 5 -EA SilentlyContinue
    $s.CounterSamples | Group-Object Path | ForEach-Object { "  {0,-75} {1,16:N2}" -f ($_.Name -replace '^\\\\[^\\]+', ''), (($_.Group | Measure-Object CookedValue -Average).Average) }
    $ctr | Where-Object { $p = New-Object Management.Automation.WildcardPattern "*$_", 'IgnoreCase, CultureInvariant'; -not @($s.CounterSamples | Where-Object { $p.IsMatch($_.Path) }) } | ForEach-Object { "  not read: $_" }
    "Power plan:"; powercfg /getactivescheme 2>&1
    "Last wake:"; powercfg /lastwake 2>&1
    "Power requests (may need admin):"; powercfg /requests 2>&1 | Select-Object -First 40
    "Processor min state, then max state (each plugged in, then on battery):"  # the last two lines in every language
    powercfg /q SCHEME_CURRENT SUB_PROCESSOR PROCTHROTTLEMIN 2>&1 | Where-Object { "$_".Trim() } | Select-Object -Last 2
    powercfg /q SCHEME_CURRENT SUB_PROCESSOR PROCTHROTTLEMAX 2>&1 | Where-Object { "$_".Trim() } | Select-Object -Last 2
    "Sleep/hibernate availability:"; powercfg /a 2>&1
    "Driver Verifier:"; verifier /querysettings 2>&1 | Select-Object -First 12
}

# ---------------- 09 gpu ----------------
Section '09_gpu' {
    Get-CimInstance Win32_VideoController | Select-Object Name, DriverVersion, DriverDate, Status, @{n = 'VRAM_GB_reported'; e = { [math]::Round($_.AdapterRAM / 1GB, 1) } }, CurrentHorizontalResolution, CurrentVerticalResolution, CurrentRefreshRate, VideoModeDescription | Format-List
    if (Get-Command nvidia-smi -EA SilentlyContinue) {
        "nvidia-smi core query:"
        nvidia-smi --query-gpu=name,driver_version,pstate,temperature.gpu,power.draw,power.limit,clocks.sm,clocks.max.sm,clocks.mem,utilization.gpu,utilization.memory,memory.used,memory.total,fan.speed --format=csv 2>&1
        "nvidia-smi pcie/throttle query:"
        nvidia-smi --query-gpu=pcie.link.gen.current,pcie.link.gen.max,pcie.link.width.current,pcie.link.width.max,clocks_throttle_reasons.active,clocks_throttle_reasons.hw_slowdown,clocks_throttle_reasons.sw_thermal_slowdown,clocks_throttle_reasons.hw_thermal_slowdown,clocks_throttle_reasons.sw_power_cap,clocks_throttle_reasons.hw_power_brake_slowdown --format=csv 2>&1
        "nvidia-smi ecc/retired:"
        nvidia-smi --query-gpu=ecc.mode.current,ecc.errors.uncorrected.aggregate.total,retired_pages.pending --format=csv 2>&1
        "nvidia-smi -q (PERFORMANCE,TEMPERATURE,POWER,CLOCK):"
        nvidia-smi -q -d 'PERFORMANCE,TEMPERATURE,POWER,CLOCK' 2>&1 | Select-Object -First 220
        "GPU compute processes:"
        nvidia-smi --query-compute-apps=pid,process_name,used_memory --format=csv 2>&1 | ForEach-Object { Hide-CutPath "$_" }
        "nvidia-smi header (utilization/mem/processes):"
        nvidia-smi 2>&1 | Select-Object -First 40 | ForEach-Object { Hide-CutPath "$_" }
    } else { 'nvidia-smi not on PATH' }
    "NVIDIA display container services:"
    Get-Service | Where-Object { $_.Name -like 'NV*' -or $_.DisplayName -like 'NVIDIA*' } | Select-Object Name, Status, StartType | Format-Table -AutoSize
}

# ---------------- 10 devices / drivers ----------------
Section '10_devices_drivers' {
    "PnP devices present but not OK:"
    Get-PnpDevice -PresentOnly -EA SilentlyContinue | Where-Object { $_.Status -ne 'OK' } | Select-Object Status, Class, FriendlyName, InstanceId | Format-Table -AutoSize
    "Devices with ConfigManagerErrorCode != 0:"
    Get-CimInstance Win32_PnPEntity | Where-Object { $_.ConfigManagerErrorCode -ne 0 } | Select-Object ConfigManagerErrorCode, Name, DeviceID | Format-Table -AutoSize
    "Key drivers by class:"
    Get-CimInstance Win32_PnPSignedDriver -EA SilentlyContinue | Where-Object { $_.DeviceClass -in 'DISPLAY', 'NET', 'MEDIA', 'SCSIADAPTER', 'HDC', 'SYSTEM', 'USB', 'BLUETOOTH', 'MONITOR', 'PROCESSOR', 'DISKDRIVE' -and $_.DriverVersion } | Sort-Object DeviceClass, DeviceName | Select-Object DeviceClass, DeviceName, DriverVersion, DriverDate, DriverProviderName, IsSigned | Format-Table -AutoSize
    "Monitors:"
    Get-CimInstance -Namespace root/wmi -ClassName WmiMonitorID -EA SilentlyContinue | ForEach-Object { "  " + (($_.UserFriendlyName | Where-Object { $_ -ne 0 } | ForEach-Object { [char]$_ }) -join '') + "  (mfg " + (($_.ManufacturerName | Where-Object { $_ -ne 0 } | ForEach-Object { [char]$_ }) -join '') + ")" }
    "Audio devices:"
    Get-CimInstance Win32_SoundDevice | Select-Object Name, Status, StatusInfo | Format-Table -AutoSize
    "USB controllers/hubs status:"
    Get-PnpDevice -PresentOnly -Class USB -EA SilentlyContinue | Select-Object Status, FriendlyName | Group-Object Status | ForEach-Object { "  {0}: {1}" -f $_.Name, $_.Count }
    "Recent driver installs (Setup log / UserPnp 20001, 30d):"
    Get-WinEvent -FilterHashtable @{LogName = 'System'; ProviderName = 'Microsoft-Windows-UserPnp'; Id = 20001, 20003; StartTime = $since30 } -EA SilentlyContinue | Select-Object -First 30 | ForEach-Object { "  {0:yyyy-MM-dd HH:mm}  {1}" -f $_.TimeCreated, (Trunc $_.Message 200) }
}

# ---------------- 11 services / startup / scheduled tasks ----------------
Section '11_services_startup_tasks' {
    "Automatic services not running:"
    Get-CimInstance Win32_Service | Where-Object { $_.StartMode -eq 'Auto' -and $_.State -ne 'Running' } | Select-Object Name, DisplayName, State, ExitCode, DelayedAutoStart | Format-Table -AutoSize
    "Key services:"
    foreach ($n in 'SysMain', 'WSearch', 'wuauserv', 'WinDefend', 'Spooler', 'Themes', 'Audiosrv', 'AudioEndpointBuilder', 'Dnscache', 'Dhcp', 'BITS', 'Schedule', 'W32Time', 'TrustedInstaller', 'DiagTrack', 'WerSvc', 'EventLog', 'wscsvc', 'SecurityHealthService', 'mpssvc', 'LanmanServer', 'LanmanWorkstation', 'ssh-agent', 'sshd', 'TermService', 'WinRM', 'RemoteRegistry', 'vmcompute', 'LxssManager', 'Winmgmt', 'PlugPlay', 'Power', 'UsoSvc', 'DoSvc', 'wisvc') {
        $svc = Get-Service -Name $n -EA SilentlyContinue
        if ($svc) { "  {0,-24} {1,-10} {2}" -f $svc.Name, $svc.Status, $svc.StartType } else { "  {0,-24} (absent)" -f $n }
    }
    "Non-Microsoft services (running; path outside Windows dir):"
    Get-CimInstance Win32_Service | Where-Object { $_.State -eq 'Running' -and -not (Test-Match $_.PathName '\\Windows\\(System32|SysWOW64|servicing|WinSxS)') } | Select-Object Name, StartMode, StartName, PathName | Format-Table -AutoSize
    "Non-Microsoft services (stopped, auto):"
    Get-CimInstance Win32_Service | Where-Object { $_.State -ne 'Running' -and $_.StartMode -eq 'Auto' -and -not (Test-Match $_.PathName '\\Windows\\(System32|SysWOW64|servicing|WinSxS)') } | Select-Object Name, StartMode, State, PathName | Format-Table -AutoSize
    "Startup commands (Win32_StartupCommand):"
    Get-CimInstance Win32_StartupCommand | Select-Object Name, Location, Command, User | Format-Table -AutoSize
    "Run / RunOnce keys:"
    foreach ($k in 'HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Run', 'HKLM:\SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Run', 'HKCU:\SOFTWARE\Microsoft\Windows\CurrentVersion\Run', 'HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\RunOnce', 'HKCU:\SOFTWARE\Microsoft\Windows\CurrentVersion\RunOnce') {
        "[$k]"
        Get-RegistryValues (Get-ItemProperty $k -EA SilentlyContinue) | ForEach-Object { "  {0} = {1}" -f $_.Name, (Trunc ([string]$_.Value) 200) }
    }
    "StartupApproved state (enabled/disabled in Task Manager):"
    foreach ($k in 'HKCU:\SOFTWARE\Microsoft\Windows\CurrentVersion\Explorer\StartupApproved\Run', 'HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Explorer\StartupApproved\Run', 'HKCU:\SOFTWARE\Microsoft\Windows\CurrentVersion\Explorer\StartupApproved\StartupFolder') {
        "[$k]"
        Get-RegistryValues (Get-ItemProperty $k -EA SilentlyContinue) | ForEach-Object {
            $b = $_.Value[0]
            $state = if ($b -eq 2 -or $b -eq 6) { 'enabled' } elseif ($b -eq 3) { 'disabled' } else { "raw=$b" }
            "  {0} = {1}" -f $_.Name, $state
        }
    }
    "Scheduled tasks:"
    $tasks = @(Get-ScheduledTask -EA SilentlyContinue)
    $info = foreach ($t in $tasks) {
        $i = $t | Get-ScheduledTaskInfo -EA SilentlyContinue
        [pscustomobject]@{
            Path = $t.TaskPath; Name = $t.TaskName; State = $t.State; LastRun = $i.LastRunTime; LastResult = ('0x{0:X}' -f $i.LastTaskResult); NextRun = $i.NextRunTime; Missed = $i.NumberOfMissedRuns
            Exec = (Trunc ((($t.Actions | ForEach-Object { $_.Execute + ' ' + $_.Arguments }) -join ' | ')) 170)
        }
    }
    "  total: $($tasks.Count)"
    "Non-Microsoft tasks (all):"
    $info | Where-Object { $_.Path -notlike '\Microsoft\*' } | Sort-Object Path, Name | Format-Table Path, Name, State, LastRun, LastResult, NextRun, Missed, Exec -AutoSize
    "Tasks with non-zero LastResult that ran in last 7d (0x41301 running, 0x41303 never ran, 0x41306 terminated), top 40:"
    $info | Where-Object { $_.LastResult -ne '0x0' -and $_.LastRun -gt $since7 } | Sort-Object LastRun -Descending | Select-Object -First 40 | Format-Table Path, Name, State, LastRun, LastResult, Missed -AutoSize
    "Task Scheduler operational events, failures (Microsoft-Windows-TaskScheduler/Operational ids 101,103,203,311; 7d; may need admin):"
    try { Get-WinEvent -FilterHashtable @{LogName = 'Microsoft-Windows-TaskScheduler/Operational'; Id = 101, 103, 203, 311; StartTime = $since7 } -EA Stop | Group-Object Id | ForEach-Object { "  id {0} x{1}" -f $_.Name, $_.Count } } catch { "  n/a: $($_.Exception.Message)" }
}

# ---------------- 12 processes ----------------
Section '12_processes' {
    $cores = [Environment]::ProcessorCount
    $p1 = Get-Process
    $map = @{}
    foreach ($p in $p1) { try { $map[$p.Id] = $p.TotalProcessorTime.TotalMilliseconds } catch { } }
    Start-Sleep -Seconds 3
    $p2 = Get-Process
    $rows = foreach ($p in $p2) {
        $prev = $map[$p.Id]
        $cpuNow = $null; try { $cpuNow = $p.TotalProcessorTime.TotalMilliseconds } catch { }
        $st = $null; try { $st = $p.StartTime } catch { }
        $path = $null; try { $path = $p.Path } catch { }
        $pct = if ($null -ne $prev -and $null -ne $cpuNow) { [math]::Round(($cpuNow - $prev) / 3000 / $cores * 100, 1) } else { $null }
        [pscustomobject]@{ Name = $p.Name; Id = $p.Id; CpuPct = $pct; WS_MB = [math]::Round($p.WorkingSet64 / 1MB); Private_MB = [math]::Round($p.PrivateMemorySize64 / 1MB); Handles = $p.HandleCount; Threads = $p.Threads.Count; Start = $st; Path = $path; Company = $p.Company }
    }
    "Process count: $($p2.Count)  Total handles: $(($p2 | Measure-Object HandleCount -Sum).Sum)  Total threads: $(($rows | Measure-Object Threads -Sum).Sum)  Logical CPUs: $cores"
    "Top 25 by CPU% (3s window, of all cores):"; $rows | Sort-Object CpuPct -Descending | Select-Object -First 25 Name, Id, CpuPct, WS_MB, Private_MB, Handles, Threads, Company | Format-Table -AutoSize
    "Top 25 by working set:"; $rows | Sort-Object WS_MB -Descending | Select-Object -First 25 Name, Id, WS_MB, Private_MB, CpuPct, Handles, Threads, Start, Company | Format-Table -AutoSize
    "Handle hogs (>3000 handles):"; $rows | Where-Object { $_.Handles -gt 3000 } | Sort-Object Handles -Descending | Select-Object Name, Id, Handles, Threads, WS_MB | Format-Table -AutoSize
    "Thread hogs (>300 threads):"; $rows | Where-Object { $_.Threads -gt 300 } | Sort-Object Threads -Descending | Select-Object Name, Id, Threads, Handles, WS_MB | Format-Table -AutoSize
    "Instance counts (top 20 names):"; $rows | Group-Object Name | Sort-Object Count -Descending | Select-Object -First 20 | ForEach-Object { "  {0,4}  {1,-30} sum WS {2,8} MB  sum CPU% {3}" -f $_.Count, $_.Name, (($_.Group | Measure-Object WS_MB -Sum).Sum), (($_.Group | Measure-Object CpuPct -Sum).Sum) }
    "Distinct process names with paths outside Windows / Program Files:"
    $rows | Where-Object { $_.Path -and -not (Test-Match $_.Path '^C:\\(Windows|Program Files|Program Files \(x86\))\\') } | Sort-Object Name -Unique | Select-Object Name, Company, Path | Format-Table -AutoSize
    "Processes started in last 24h (newest first, max 40):"
    $rows | Where-Object { $_.Start -and $_.Start -gt (Get-Date).AddHours(-24) } | Sort-Object Start -Descending | Select-Object -First 40 Start, Name, Id, WS_MB, Company | Format-Table -AutoSize
    "Long-lived heavy processes (started before last 24h, WS > 500 MB):"
    $rows | Where-Object { $_.Start -and $_.Start -lt (Get-Date).AddHours(-24) -and $_.WS_MB -gt 500 } | Sort-Object WS_MB -Descending | Select-Object Start, Name, Id, WS_MB, Private_MB, Handles | Format-Table -AutoSize
}

# ---------------- 13 network ----------------
Section '13_network' {
    "Adapters:"
    Get-NetAdapter -EA SilentlyContinue | Select-Object Name, InterfaceDescription, Status, LinkSpeed, MediaConnectionState, DriverVersionString, DriverDate, MacAddress | Format-Table -AutoSize
    "IP config (up adapters):"  # not with Get-NetIPConfiguration, which fails where two adapters share an interface
    Get-NetAdapter -EA SilentlyContinue | Where-Object { $_.Status -eq 'Up' } | ForEach-Object {
        $ip = Get-NetIPAddress -InterfaceIndex $_.ifIndex -AddressFamily IPv4 -EA SilentlyContinue
        $route = Get-NetRoute -InterfaceIndex $_.ifIndex -DestinationPrefix '0.0.0.0/0' -EA SilentlyContinue
        $dns = Get-DnsClientServerAddress -InterfaceIndex $_.ifIndex -EA SilentlyContinue
        "  {0}: IPv4={1} GW={2} DNS={3}" -f $_.Name, ($ip.IPAddress -join ','), ($route.NextHop -join ','), ($dns.ServerAddresses -join ',')
    }
    "Connection profiles:"; Get-NetConnectionProfile -EA SilentlyContinue | Select-Object Name, InterfaceAlias, NetworkCategory, IPv4Connectivity, IPv6Connectivity | Format-Table -AutoSize
    "Firewall profiles:"; Get-NetFirewallProfile -EA SilentlyContinue | Select-Object Name, Enabled, DefaultInboundAction, DefaultOutboundAction | Format-Table -AutoSize
    $procs = @{}; Get-Process | ForEach-Object { $procs[$_.Id] = $_.Name }
    "Listening TCP ports (with owning process):"
    Get-NetTCPConnection -State Listen -EA SilentlyContinue | Sort-Object LocalPort | Select-Object LocalAddress, LocalPort, OwningProcess, @{n = 'Proc'; e = { $procs[[int]$_.OwningProcess] } } | Format-Table -AutoSize
    "Established connections per process (top 20):"
    Get-NetTCPConnection -State Established -EA SilentlyContinue | Group-Object OwningProcess | Sort-Object Count -Descending | Select-Object -First 20 | ForEach-Object { "  {0,4}  {1} (pid {2})" -f $_.Count, $procs[[int]$_.Name], $_.Name }
    "Connection state totals:"; Get-NetTCPConnection -EA SilentlyContinue | Group-Object State | Sort-Object Count -Descending | ForEach-Object { "  {0,5}  {1}" -f $_.Count, $_.Name }
    "Gateway reachability (4 pings):"
    $gw = (Get-NetRoute -DestinationPrefix '0.0.0.0/0' -EA SilentlyContinue | Sort-Object RouteMetric | Select-Object -First 1).NextHop
    if ($gw) { ping.exe -n 4 -w 1000 $gw 2>&1 } else { "  no default route" }
    "DNS resolution test:"; Resolve-DnsName microsoft.com -Type A -EA SilentlyContinue | Select-Object Name, IPAddress, TTL | Format-Table -AutoSize
    "Hosts file (non-comment lines):"; Get-Content C:\Windows\System32\drivers\etc\hosts -EA SilentlyContinue | Where-Object { $_ -match '\S' -and $_ -notmatch '^\s*#' }
    "User proxy settings:"; Get-ItemProperty 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Internet Settings' -EA SilentlyContinue | Select-Object ProxyEnable, ProxyServer, AutoConfigURL | Format-List
    "winhttp proxy:"; netsh winhttp show proxy 2>&1
    "Interface statistics (netstat -e):"; netstat -e 2>&1
    "Adapter advanced: power saving / offloads (Ethernet only):"
    Get-NetAdapter -Physical -EA SilentlyContinue | Where-Object { $_.Status -eq 'Up' } | ForEach-Object { $a = $_; Get-NetAdapterAdvancedProperty -Name $a.Name -EA SilentlyContinue | Where-Object { "$($_.DisplayName) $($_.RegistryKeyword)" -match 'Energy|EEE|Power|Green|Speed|Duplex|Interrupt|Jumbo|Flow' } | ForEach-Object { "  {0}: {1} = {2}" -f $a.Name, $_.DisplayName, $_.DisplayValue } }
}

# ---------------- 14 security / updates ----------------
Section '14_security_updates' {
    "Defender status:"
    Get-MpComputerStatus -EA SilentlyContinue | Select-Object AMServiceEnabled, AntivirusEnabled, RealTimeProtectionEnabled, BehaviorMonitorEnabled, IoavProtectionEnabled, NISEnabled, IsTamperProtected, AMEngineVersion, AntivirusSignatureVersion, AntivirusSignatureLastUpdated, AntivirusSignatureAge, QuickScanEndTime, QuickScanAge, FullScanEndTime, FullScanAge, ComputerState, DeviceControlState | Format-List
    "Defender threat detections (newest 20, all history):"
    Get-MpThreatDetection -EA SilentlyContinue | Sort-Object InitialDetectionTime -Descending | Select-Object -First 20 InitialDetectionTime, ThreatID, ProcessName, ActionSuccess, CurrentThreatExecutionStatusID, Resources | Format-List
    "Defender threat catalog:"; Get-MpThreat -EA SilentlyContinue | Select-Object ThreatName, SeverityID, IsActive, DidThreatExecute | Format-Table -AutoSize
    $pref = Get-MpPreference -EA SilentlyContinue
    "Defender preferences:"
    "  ExclusionPath count: $(@($pref.ExclusionPath).Count)"
    $pref.ExclusionPath | ForEach-Object { "    $_" }
    "  ExclusionProcess: $($pref.ExclusionProcess -join '; ')"
    "  ExclusionExtension: $($pref.ExclusionExtension -join '; ')"
    "  DisableRealtimeMonitoring=$($pref.DisableRealtimeMonitoring) DisableBehaviorMonitoring=$($pref.DisableBehaviorMonitoring) MAPSReporting=$($pref.MAPSReporting) SubmitSamplesConsent=$($pref.SubmitSamplesConsent) PUAProtection=$($pref.PUAProtection) EnableControlledFolderAccess=$($pref.EnableControlledFolderAccess) ScanAvgCPULoadFactor=$($pref.ScanAvgCPULoadFactor) ScanScheduleDay=$($pref.ScanScheduleDay) ScanScheduleTime=$($pref.ScanScheduleTime)"
    "Security Center AV products:"; Get-CimInstance -Namespace root/SecurityCenter2 -ClassName AntiVirusProduct -EA SilentlyContinue | Select-Object displayName, productState, timestamp | Format-Table -AutoSize
    "Defender operational events (30d, detection/protection-state ids):"
    Get-WinEvent -FilterHashtable @{LogName = 'Microsoft-Windows-Windows Defender/Operational'; Id = 1006, 1007, 1008, 1015, 1116, 1117, 1118, 1119, 1120, 5001, 5004, 5007, 5008, 5010, 5012, 2001, 2003; StartTime = $since30 } -EA SilentlyContinue | Select-Object -First 40 | ForEach-Object { "  {0:yyyy-MM-dd HH:mm}  {1,5}  {2}" -f $_.TimeCreated, $_.Id, (Trunc $_.Message 240) }
    "Local users:"; Get-LocalUser -EA SilentlyContinue | Select-Object Name, Enabled, LastLogon, PasswordLastSet, PasswordRequired, Description | Format-Table -AutoSize
    "Administrators group:"; Get-LocalGroupMember -SID S-1-5-32-544 -EA SilentlyContinue | Select-Object Name, PrincipalSource, ObjectClass | Format-Table -AutoSize
    "Remote Desktop Users group:"; Get-LocalGroupMember -SID S-1-5-32-555 -EA SilentlyContinue | Select-Object Name | Format-Table -AutoSize
    "RDP: fDenyTSConnections=$((Get-ItemProperty 'HKLM:\SYSTEM\CurrentControlSet\Control\Terminal Server' -EA SilentlyContinue).fDenyTSConnections) (1 = RDP disabled)"
    $pol = Get-ItemProperty 'HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Policies\System' -EA SilentlyContinue
    "UAC: EnableLUA=$($pol.EnableLUA) ConsentPromptBehaviorAdmin=$($pol.ConsentPromptBehaviorAdmin) PromptOnSecureDesktop=$($pol.PromptOnSecureDesktop)"
    "Secure Boot: $(try { Confirm-SecureBootUEFI } catch { 'n/a: ' + $_.Exception.Message })"
    "TPM:"; try { Get-Tpm -EA Stop | Select-Object TpmPresent, TpmReady, TpmEnabled, TpmActivated | Format-List } catch { "  n/a: $($_.Exception.Message)" }
    "Failed logons (Security 4625, 7d; needs admin):"; try { $f = @(Get-WinEvent -FilterHashtable @{LogName = 'Security'; Id = 4625; StartTime = $since7 } -EA Stop); "  count: $($f.Count)" } catch { "  n/a: $($_.Exception.Message)" }
    "New services installed (System 7045, 30d):"
    Get-WinEvent -FilterHashtable @{LogName = 'System'; ProviderName = 'Service Control Manager'; Id = 7045; StartTime = $since30 } -EA SilentlyContinue | Select-Object -First 20 | ForEach-Object { "  {0:yyyy-MM-dd HH:mm}  {1}" -f $_.TimeCreated, (Trunc $_.Message 200) }
    "Windows Update last success times:"
    $wu = 'HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\WindowsUpdate\Auto Update\Results'
    foreach ($s in 'Detect', 'Download', 'Install') { "  {0}: {1}" -f $s, (Get-ItemProperty "$wu\$s" -EA SilentlyContinue).LastSuccessTime }
    "Installed hotfixes (newest 15):"; Get-HotFix -EA SilentlyContinue | Sort-Object InstalledOn -Descending | Select-Object -First 15 HotFixID, Description, InstalledOn | Format-Table -AutoSize
    "WU client events (30d; 19 installed, 20 failed, 43 install started, 44 download started):"
    Get-WinEvent -FilterHashtable @{LogName = 'System'; ProviderName = 'Microsoft-Windows-WindowsUpdateClient'; StartTime = $since30 } -EA SilentlyContinue | Select-Object -First 40 | ForEach-Object { "  {0:yyyy-MM-dd HH:mm}  {1,3}  {2}" -f $_.TimeCreated, $_.Id, (Trunc $_.Message 170) }
    "WU policies:"; Get-ItemProperty 'HKLM:\SOFTWARE\Policies\Microsoft\Windows\WindowsUpdate\AU' -EA SilentlyContinue | Select-Object NoAutoUpdate, AUOptions, UseWUServer | Format-List
    "WU pause state:"; Get-ItemProperty 'HKLM:\SOFTWARE\Microsoft\WindowsUpdate\UX\Settings' -EA SilentlyContinue | Select-Object PauseUpdatesExpiryTime, PauseFeatureUpdatesStartTime, PauseQualityUpdatesStartTime, ActiveHoursStart, ActiveHoursEnd | Format-List
    "Windows Security health (wscsvc): $((Get-Service wscsvc -EA SilentlyContinue).Status)   WinDefend: $((Get-Service WinDefend -EA SilentlyContinue).Status)"
}

# ---------------- 15 installed apps (recent changes) ----------------
Section '15_installed_apps_recent' {
    $keys = 'HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\*', 'HKLM:\SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall\*', 'HKCU:\SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\*'
    $apps = @(Get-ItemProperty $keys -EA SilentlyContinue | Where-Object { $_.DisplayName } | Select-Object DisplayName, DisplayVersion, Publisher, InstallDate)
    "Installed apps (registry): $($apps.Count)"
    $cut = (Get-Date).AddDays(-45).ToString('yyyyMMdd')
    "Installed/updated in last 45 days (InstallDate yyyymmdd, newest first):"
    $apps | Where-Object { $_.InstallDate -and $_.InstallDate -ge $cut } | Sort-Object InstallDate -Descending | Format-Table InstallDate, DisplayName, DisplayVersion, Publisher -AutoSize
    "Security/system-affecting software present (AV, VPN, overlays, RGB, tuning, virtualization, remote access):"
    $apps | Where-Object { Test-Match $_.DisplayName 'antivirus|norton|mcafee|avast|avg|kaspersky|bitdefender|malwarebytes|vpn|nord|express|proton|wireguard|tailscale|zerotier|hamachi|overlay|rivatuner|afterburner|icue|armoury|aura|razer|synapse|logitech|g hub|corsair|nzxt|cam |lian|signalrgb|openrgb|hwinfo|throttlestop|process lasso|vmware|virtualbox|hyper-v|docker|wsl|teamviewer|anydesk|parsec|rustdesk|chrome remote|discord|steam|epic|battle\.net|gog|ea app|ubisoft|riot|vanguard|faceit|easy anti|battleye|wallpaper engine|voicemeeter|wave link|elgato|obs|nvidia|geforce|amd|intel|realtek|asus|msi|gigabyte|asrock' } | Sort-Object DisplayName | Format-Table DisplayName, DisplayVersion, Publisher -AutoSize
}

# ---------------- 16 display / input / user session ----------------
Section '16_display_session_misc' {
    "Display config (DXGI-level):"
    Get-CimInstance Win32_DesktopMonitor -EA SilentlyContinue | Select-Object Name, Status, ScreenWidth, ScreenHeight | Format-Table -AutoSize
    "Logged-on sessions:"; query user 2>&1
    "Explorer restarts today (Application Error / Hang naming explorer.exe, 7d):"
    Get-WinEvent -FilterHashtable @{LogName = 'Application'; ProviderName = 'Application Error', 'Application Hang'; StartTime = $since7 } -EA SilentlyContinue | Where-Object { $_.Message -match '(?i)explorer\.exe|dwm\.exe|ShellExperienceHost|StartMenuExperienceHost|SearchHost|widgets' } | Select-Object -First 15 | ForEach-Object { "  {0:yyyy-MM-dd HH:mm}  {1}" -f $_.TimeCreated, (Trunc $_.Message 180) }
    "DWM / shell events (Microsoft-Windows-Dwm-Core, 7d):"
    Get-WinEvent -FilterHashtable @{LogName = 'Application'; ProviderName = 'Desktop Window Manager'; StartTime = $since7 } -EA SilentlyContinue | Select-Object -First 10 | ForEach-Object { "  {0:yyyy-MM-dd HH:mm}  {1}" -f $_.TimeCreated, (Trunc $_.Message 180) }
    "Windows Search indexer status:"
    "  WSearch service state: $((Get-Service WSearch -EA SilentlyContinue).Status)"
    "Fonts / temp dir sizes (bounded, no listing):"
    $tmp = [IO.Path]::GetTempPath()
    $tsum = (Get-ChildItem $tmp -Recurse -File -EA SilentlyContinue | Measure-Object Length -Sum).Sum
    "  user temp: {0:N1} GB  ({1})" -f ($tsum / 1GB), (Split-Path $tmp -Leaf)
    $wtmp = 'C:\Windows\Temp'
    $wsum = (Get-ChildItem $wtmp -Recurse -File -EA SilentlyContinue | Measure-Object Length -Sum).Sum
    "  windows temp: {0:N1} GB" -f ($wsum / 1GB)
    $sd = 'C:\Windows\SoftwareDistribution\Download'
    if (Test-Path $sd) { $ssum = (Get-ChildItem $sd -Recurse -File -EA SilentlyContinue | Measure-Object Length -Sum).Sum; "  SoftwareDistribution\Download: {0:N1} GB" -f ($ssum / 1GB) }
    "Windows.old present: $(Test-Path 'C:\Windows.old')"
    "Hibernation file: $(if (Test-Path 'C:\hiberfil.sys') { '{0:N1} GB' -f ((Get-Item 'C:\hiberfil.sys' -Force -EA SilentlyContinue).Length / 1GB) } else { 'absent' })"
    "Pagefile on C: $(if (Test-Path 'C:\pagefile.sys') { '{0:N1} GB' -f ((Get-Item 'C:\pagefile.sys' -Force -EA SilentlyContinue).Length / 1GB) } else { 'absent' })"
    "Swapfile on C: $(if (Test-Path 'C:\swapfile.sys') { '{0:N1} GB' -f ((Get-Item 'C:\swapfile.sys' -Force -EA SilentlyContinue).Length / 1GB) } else { 'absent' })"
}

# ---------------- index ----------------
$idx = ($script:index -join "`n")
Set-Content -LiteralPath (Join-Path $OutDir '_index.txt') -Value $idx -Encoding UTF8
"COLLECTION COMPLETE -> $OutDir"
$idx
