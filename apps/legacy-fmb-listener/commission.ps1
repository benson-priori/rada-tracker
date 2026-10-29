param(
    [Parameter(Mandatory = $true)][string]$Imei,
    [string]$Plate = "",
    [switch]$SkipIgnition
)
$cmd = @("commission", $Imei)
if ($Plate) { $cmd += @("--plate", "'$Plate'") }
if ($SkipIgnition) { $cmd += "--skip-ignition" }
ssh -t root@164.90.218.101 fmbctl @cmd
