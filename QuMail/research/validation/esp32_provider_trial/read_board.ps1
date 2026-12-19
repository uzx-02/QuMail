param([Parameter(Mandatory)][ValidatePattern('^COM[0-9]+$')][string]$Port)
$ErrorActionPreference = 'Stop'
$serial = [IO.Ports.SerialPort]::new($Port,115200)
$serial.ReadTimeout = 3000
try {
    $serial.Open()
    Start-Sleep -Milliseconds 1600
    $serial.WriteLine('STOP')
    Start-Sleep -Milliseconds 150
    $serial.DiscardInBuffer()
    $serial.WriteLine('TRNG_PING')
    if ($serial.ReadLine().Trim() -ne 'TRNG_READY:ZENER_TRNG_ESP32') {
        throw 'Unexpected board handshake'
    }
    $sample = [byte[]]::new(32)
    $offset = 0
    $deadline = [DateTime]::UtcNow.AddSeconds(10)
    while ($offset -lt $sample.Length -and [DateTime]::UtcNow -lt $deadline) {
        $offset += $serial.Read($sample,$offset,$sample.Length-$offset)
    }
    if ($offset -ne $sample.Length) { throw 'Incomplete sample' }
    [Convert]::ToBase64String($sample)
} finally {
    if ($serial.IsOpen) { $serial.WriteLine('STOP') }
    $serial.Dispose()
}
