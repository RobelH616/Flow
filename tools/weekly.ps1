# Weekly study dispatch: run by Task Scheduler ("Uni Vault weekly review").
$vault = Split-Path -Parent $PSScriptRoot
Set-Location $vault
$env:PATH = "$env:USERPROFILE\.local\bin;$env:PATH"
New-Item -ItemType Directory -Force "$vault\Weekly" | Out-Null
$stamp = Get-Date -Format "yyyy-MM-dd"
claude -p "Run the weekly-review skill." *> "$vault\Weekly\.run-$stamp.log"
