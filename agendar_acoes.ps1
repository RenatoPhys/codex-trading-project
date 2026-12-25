# Registra apenas o atualizador de acoes, na sessao interativa do usuario atual.
[CmdletBinding()]
param()

$ErrorActionPreference = 'Stop'
$nome = 'Atualizar acoes B3 - Rico MT5'
$python = Join-Path $env:USERPROFILE 'anaconda3\pythonw.exe'
$argumentos = '-m barras.atualizar_acoes'
$usuario = [System.Security.Principal.WindowsIdentity]::GetCurrent()
$horario = [datetime]::Today.AddHours(21).AddMinutes(45)
$limite = New-TimeSpan -Hours 2
$intervalo = New-TimeSpan -Minutes 15

foreach ($arquivo in @($python, (Join-Path $PSScriptRoot 'barras\atualizar_acoes.py'))) {
    if (-not (Test-Path -LiteralPath $arquivo -PathType Leaf)) {
        throw "Arquivo necessario ausente em $arquivo"
    }
}

# A consulta precisa concluir sem erros antes de considerar o nome livre.
$atual = Get-ScheduledTask -TaskPath '\' | Where-Object { $_.TaskName -eq $nome }
if ($atual) {
    $acao = $atual.Actions[0]
    $gatilho = $atual.Triggers[0]
    $opcoes = $atual.Settings
    $conta = $atual.Principal.UserId
    if ($conta -and $conta -notlike 'S-1-*') {
        $conta = [System.Security.Principal.NTAccount]::new($conta).Translate(
            [System.Security.Principal.SecurityIdentifier]).Value
    }
    $igual = (
        $atual.Actions.Count -eq 1 -and $acao.Execute -eq $python -and
        $acao.Arguments -ceq $argumentos -and $acao.WorkingDirectory -eq $PSScriptRoot -and
        $conta -eq $usuario.User.Value -and $atual.Principal.LogonType -eq 'Interactive' -and
        $atual.Principal.RunLevel -eq 'Limited' -and $atual.Triggers.Count -eq 1 -and
        $gatilho.CimClass.CimClassName -eq 'MSFT_TaskDailyTrigger' -and $gatilho.Enabled -and
        $gatilho.DaysInterval -eq 1 -and -not $gatilho.EndBoundary -and
        -not $gatilho.Repetition.Interval -and $gatilho.StartBoundary -and
        ([datetime]$gatilho.StartBoundary).TimeOfDay -eq $horario.TimeOfDay -and
        $opcoes.Enabled -and $opcoes.StartWhenAvailable -and -not $opcoes.WakeToRun -and
        $opcoes.DisallowStartIfOnBatteries -and $opcoes.MultipleInstances -eq 'IgnoreNew' -and
        $opcoes.RestartCount -eq 2 -and
        [System.Xml.XmlConvert]::ToTimeSpan($opcoes.RestartInterval) -eq $intervalo -and
        [System.Xml.XmlConvert]::ToTimeSpan($opcoes.ExecutionTimeLimit) -eq $limite
    )
    if (-not $igual) {
        throw "Ja existe outra configuracao para '$nome'. A tarefa foi preservada."
    }
    Write-Output $atual
    return
}

$acao = New-ScheduledTaskAction -Execute $python -Argument $argumentos -WorkingDirectory $PSScriptRoot
$gatilho = New-ScheduledTaskTrigger -Daily -At $horario -DaysInterval 1
$principal = New-ScheduledTaskPrincipal -UserId $usuario.Name -LogonType Interactive -RunLevel Limited
$opcoes = New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew -StartWhenAvailable `
    -WakeToRun:$false -AllowStartIfOnBatteries:$false -ExecutionTimeLimit $limite `
    -RestartCount 2 -RestartInterval $intervalo
Register-ScheduledTask -TaskPath '\' -TaskName $nome -Action $acao -Trigger $gatilho `
    -Principal $principal -Settings $opcoes -Description 'Atualiza candles de acoes e units da B3 via Rico-DEMO no MT5.'
