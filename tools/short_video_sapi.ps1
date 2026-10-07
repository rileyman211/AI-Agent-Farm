param(
  [Parameter(Mandatory=$true)][string]$TextFile,
  [Parameter(Mandatory=$true)][string]$OutputWav
)

$ErrorActionPreference = "Stop"
Add-Type -AssemblyName System.Speech

$text = Get-Content -LiteralPath $TextFile -Raw -Encoding UTF8
if ([string]::IsNullOrWhiteSpace($text)) {
  throw "Narration text is empty."
}

$out = [System.IO.Path]::GetFullPath($OutputWav)
$dir = Split-Path -Parent $out
if ($dir) { New-Item -ItemType Directory -Path $dir -Force | Out-Null }

$synth = New-Object System.Speech.Synthesis.SpeechSynthesizer
try {
  $synth.Rate = 1
  $synth.Volume = 100
  $synth.SetOutputToWaveFile($out)
  $synth.Speak($text)
} finally {
  $synth.Dispose()
}

if (-not (Test-Path -LiteralPath $out) -or (Get-Item -LiteralPath $out).Length -le 0) {
  throw "Narration WAV was not created."
}
Write-Output $out
