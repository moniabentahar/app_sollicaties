@echo off
REM Start een volledige scan rechtstreeks op deze PC (zonder de app/tunnel).
REM De backend moet draaien (de watchdog start hem automatisch).
powershell -NoProfile -Command "try { $r = Invoke-RestMethod -Method Post -Uri 'http://localhost:8000/api/scan/run' -TimeoutSec 20; Write-Host 'Scan gestart. Een volledige scan duurt ongeveer 25 minuten; daarna staan de resultaten in de app.' -ForegroundColor Green } catch { if ($_.Exception.Response.StatusCode.value__ -eq 409) { Write-Host 'Er loopt al een scan.' -ForegroundColor Yellow } else { Write-Host ('Scan kon niet starten: ' + $_.Exception.Message) -ForegroundColor Red; Write-Host 'Draait de backend? Start dan scripts\start-local.bat.' } }"
echo.
pause
