@echo off
cd /d "%~dp0"
py -3.14 setup_wol.py
start "" /min pyw -3.14 agent.py --name "%COMPUTERNAME%" --interval 5
exit
