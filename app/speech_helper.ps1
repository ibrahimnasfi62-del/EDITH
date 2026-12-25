# Offline speech helper: Windows' built-in System.Speech recogniser (en-US dictation grammar,
# default microphone). Controlled over stdin; answers on stdout, one line per message.
#   in : START | STOP | QUIT
#   out: READY | LISTENING | LEVEL <0-100> | RESULT <text> | NONE | ERROR <message>
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
function Say([string]$line) { [Console]::Out.WriteLine($line); [Console]::Out.Flush() }

try {
    Add-Type -AssemblyName System.Speech
    $culture = New-Object System.Globalization.CultureInfo 'en-US'
    $engine = New-Object System.Speech.Recognition.SpeechRecognitionEngine($culture)
    $engine.LoadGrammar((New-Object System.Speech.Recognition.DictationGrammar))
    $engine.BabbleTimeout = [TimeSpan]::Zero
    $engine.InitialSilenceTimeout = [TimeSpan]::Zero
    $engine.EndSilenceTimeout = [TimeSpan]::FromMilliseconds(600)
    $engine.EndSilenceTimeoutAmbiguous = [TimeSpan]::FromMilliseconds(900)
    $null = Register-ObjectEvent -InputObject $engine -EventName SpeechRecognized -SourceIdentifier SR_REC
    $null = Register-ObjectEvent -InputObject $engine -EventName AudioLevelUpdated -SourceIdentifier SR_LVL
    $null = Register-ObjectEvent -InputObject $engine -EventName RecognizeCompleted -SourceIdentifier SR_DONE
} catch {
    Say ("ERROR engine: " + $_.Exception.Message)
    exit 1
}

$parts = New-Object System.Collections.ArrayList
$listening = $false
$stopping = $false
$lastLevel = -1
# [Console]::In.ReadLineAsync() blocks until a line arrives; a StreamReader on the raw handle does not.
$stdin = New-Object System.IO.StreamReader([Console]::OpenStandardInput(), [System.Text.Encoding]::UTF8)
$readTask = $stdin.ReadLineAsync()
Say 'READY'

while ($true) {
    if ($readTask.IsCompleted) {
        $cmd = $readTask.Result
        if ($null -eq $cmd) { break }                       # stdin closed: parent is gone
        $cmd = $cmd.Trim().ToUpper()
        $readTask = $stdin.ReadLineAsync()
        if ($cmd -eq 'QUIT') { break }
        elseif ($cmd -eq 'START') {
            if (-not $listening) {
                $parts.Clear()
                $stopping = $false
                try {
                    $engine.SetInputToDefaultAudioDevice()
                    $engine.RecognizeAsync([System.Speech.Recognition.RecognizeMode]::Multiple)
                    $listening = $true
                    Say 'LISTENING'
                } catch {
                    $msg = $_.Exception.Message
                    if ($_.Exception.InnerException) { $msg = $_.Exception.InnerException.Message }
                    Say ("ERROR nomic: " + $msg)
                }
            }
        }
        elseif ($cmd -eq 'STOP') {
            if ($listening -and -not $stopping) {
                $stopping = $true
                try { $engine.RecognizeAsyncStop() } catch { Say ("ERROR stop: " + $_.Exception.Message); $listening = $false; $stopping = $false }
            }
        }
    }
    $ev = Wait-Event -Timeout 0.02
    if ($null -ne $ev) {
        try {
            switch ($ev.SourceIdentifier) {
                'SR_REC' {
                    $r = $ev.SourceEventArgs.Result
                    if ($null -ne $r -and $r.Text) { [void]$parts.Add($r.Text) }
                }
                'SR_LVL' {
                    $lv = [int]$ev.SourceEventArgs.AudioLevel
                    if ($lv -ne $lastLevel -and $listening) { $lastLevel = $lv; Say ("LEVEL " + $lv) }
                }
                'SR_DONE' {
                    $listening = $false
                    $stopping = $false
                    try { $engine.SetInputToNull() } catch {}
                    $err = $ev.SourceEventArgs.Error
                    if ($null -ne $err) { Say ("ERROR nomic: " + $err.Message) }
                    elseif ($parts.Count -gt 0) { Say ("RESULT " + (($parts -join ' ') -replace "[\r\n]+", ' ')) }
                    else { Say 'NONE' }
                    $parts.Clear()
                }
            }
        } finally {
            Remove-Event -EventIdentifier $ev.EventIdentifier -ErrorAction SilentlyContinue
        }
    }
}
try { $engine.Dispose() } catch {}
