"""Однократная настройка Wake-on-LAN в Windows без изменений BIOS и перезапуска сетевых адаптеров."""
import ctypes
import json
import os
from pathlib import Path
import subprocess
import sys
import time

STATE_VERSION=1
STATE_PATH=Path(__file__).resolve().with_name('wol-setup.json')

# Меняем только поддерживаемые параметры Magic Packet на физических адаптерах.
# Не меняем firewall, схему питания, гибернацию, BIOS и состояние адаптеров.
SETUP_SCRIPT=r'''
$ErrorActionPreference='Stop'
[Console]::OutputEncoding=New-Object System.Text.UTF8Encoding($false)
$OutputEncoding=[Console]::OutputEncoding
$powercfg=Join-Path $env:SystemRoot 'System32\powercfg.exe'
$programmable=@(& $powercfg /devicequery wake_programmable)
if($LASTEXITCODE -ne 0){throw 'Cannot query programmable wake devices'}
$rows=@()
foreach($adapter in @(Get-NetAdapter -Physical -ErrorAction Stop)){
 $row=[ordered]@{name=$adapter.InterfaceDescription;magic='unsupported';wake='not_available';errors=@()}
 try{
  $power=Get-NetAdapterPowerManagement -InputObject $adapter -ErrorAction Stop
  if([string]$power.WakeOnMagicPacket -ne 'Unsupported'){
   Enable-NetAdapterPowerManagement -InputObject $adapter -WakeOnMagicPacket -NoRestart -Confirm:$false -ErrorAction Stop | Out-Null
   $verify=Get-NetAdapterPowerManagement -InputObject $adapter -ErrorAction Stop
   $row.magic=if([string]$verify.WakeOnMagicPacket -eq 'Enabled'){'enabled'}else{'pending_restart'}
  }
 }catch{$row.errors+=('Power management: '+$_.Exception.Message)}
 try{
  $property=@(Get-NetAdapterAdvancedProperty -Name $adapter.Name -AllProperties -ErrorAction Stop | Where-Object {$_.RegistryKeyword -eq '*WakeOnMagicPacket'})
  foreach($item in $property){
   if($item.RegistryValue -notcontains '1'){$item | Set-NetAdapterAdvancedProperty -RegistryValue @('1') -NoRestart -Confirm:$false -ErrorAction Stop | Out-Null}
  }
 }catch{$row.errors+=('Driver setting: '+$_.Exception.Message)}
 $wakeName=@($programmable | Where-Object {$_.Trim() -eq $adapter.InterfaceDescription})
 if($wakeName.Count -eq 1){
  & $powercfg /deviceenablewake ($wakeName[0].Trim()) | Out-Null
  if($LASTEXITCODE -eq 0){$row.wake='enabled'}else{$row.errors+='Wake permission was rejected'}
 }
 $rows+=[pscustomobject]$row
}
$armed=@(& $powercfg /devicequery wake_armed)
if($LASTEXITCODE -ne 0){throw 'Cannot verify armed wake devices'}
$armedNames=@($armed | ForEach-Object {$_.Trim()})
foreach($row in $rows){if($row.wake -eq 'enabled' -and $armedNames -notcontains $row.name){$row.wake='not_verified'}}
$configured=@($rows | Where-Object {$_.magic -eq 'enabled' -and $_.wake -eq 'enabled' -and $_.errors.Count -eq 0}).Count
$status=if($rows.Count -eq 0){'unsupported'}elseif($configured -eq $rows.Count){'configured'}else{'partial'}
[pscustomobject]@{status=$status;adapters=$rows;restart_may_be_required=$true} | ConvertTo-Json -Depth 6 -Compress
'''


def ps_literal(value):
    return "'"+str(value).replace("'","''")+"'"


def powershell(script,*,timeout=120):
    executable=Path(os.environ.get('SystemRoot',r'C:\Windows'))/'System32/WindowsPowerShell/v1.0/powershell.exe'
    return subprocess.run([str(executable),'-NoLogo','-NoProfile','-NonInteractive','-Command',script],
        capture_output=True,text=True,encoding='utf-8',errors='replace',timeout=timeout,
        creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))


def write_state(result,path=STATE_PATH):
    data=dict(result,version=STATE_VERSION,checked_at=int(time.time()))
    temporary=path.with_suffix('.json.tmp')
    temporary.write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding='utf-8')
    os.replace(temporary,path)


def cached(path=STATE_PATH):
    try:
        result=json.loads(path.read_text(encoding='utf-8'))
        return result.get('version')==STATE_VERSION and result.get('status') in {'configured','partial','unsupported'}
    except (OSError,ValueError,AttributeError):
        return False


def main(argv=None):
    argv=sys.argv[1:] if argv is None else argv
    if sys.platform!='win32':
        return 0
    if '--force' not in argv and '--elevated' not in argv and cached():
        return 0
    if not ctypes.windll.shell32.IsUserAnAdmin():
        if '--elevated' in argv:
            write_state({'status':'failed','error':'Administrator access was not granted'});return 1
        arguments=subprocess.list2cmdline([str(Path(__file__).resolve()),'--elevated'])
        script=("$ErrorActionPreference='Stop'; try { $p=Start-Process -FilePath "+ps_literal(sys.executable)+
                ' -ArgumentList '+ps_literal(arguments)+" -Verb RunAs -Wait -PassThru -WindowStyle Hidden; exit $p.ExitCode } catch { exit 1 }")
        try:
            result=powershell(script,timeout=300)
            if result.returncode:
                write_state({'status':'declined','error':'WoL setup requires Windows administrator approval'})
            return result.returncode
        except (OSError,subprocess.TimeoutExpired):
            write_state({'status':'failed','error':'Could not start elevated WoL setup'});return 1
    try:
        result=powershell(SETUP_SCRIPT)
        if result.returncode:
            write_state({'status':'failed','error':'Windows or the NIC driver rejected setup'});return 1
        data=json.loads(result.stdout.strip().lstrip('\ufeff'))
        if data.get('status') not in {'configured','partial','unsupported'}:
            raise ValueError('Unexpected WoL setup result')
        write_state(data)
        return 0
    except (OSError,ValueError,subprocess.TimeoutExpired):
        write_state({'status':'failed','error':'Could not verify Windows WoL settings'});return 1


if __name__=='__main__':
    raise SystemExit(main())
