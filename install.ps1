# Instalador de afkore: https://github.com/WarsXxProgrammer/afkore
# Descarga afkore desde GitHub, lo instala en tu usuario (sin permisos de administrador),
# crea el acceso directo en Inicio y en el escritorio y lo abre. Nada más.
& {
    $ErrorActionPreference = 'Stop'
    $ProgressPreference = 'SilentlyContinue'
    [Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12

    $zipUrl = 'https://github.com/WarsXxProgrammer/afkore/raw/descargas/afkore.zip'
    $test = [bool]$env:AFKORE_DIR   # solo para probar el instalador en otra carpeta
    $dir = if ($test) { $env:AFKORE_DIR } else { Join-Path $env:LOCALAPPDATA 'Programs\afkore' }
    $tmp = Join-Path $env:TEMP ('afkore-' + [guid]::NewGuid().ToString('N').Substring(0, 8))

    try { $Host.UI.RawUI.WindowTitle = 'Instalando afkore' } catch { }
    Write-Host ''
    Write-Host '  afkore' -ForegroundColor DarkYellow
    Write-Host '  Instalando, tarda unos segundos...' -ForegroundColor Gray
    Write-Host ''

    try {
        New-Item -ItemType Directory -Force $tmp | Out-Null
        $zip = Join-Path $tmp 'afkore.zip'

        Write-Host '  [1/3] Descargando (32 MB)' -ForegroundColor Gray
        try { Invoke-WebRequest $zipUrl -OutFile $zip -UseBasicParsing }
        catch { & "$env:SystemRoot\System32\curl.exe" -sSfL $zipUrl -o $zip; if ($LASTEXITCODE) { throw 'No se pudo descargar afkore. Mira tu conexión.' } }

        Write-Host '  [2/3] Instalando' -ForegroundColor Gray
        Expand-Archive $zip (Join-Path $tmp 'x') -Force
        $src = Get-ChildItem (Join-Path $tmp 'x') -Recurse -Filter 'Afkore.pyw' | Select-Object -First 1
        if (-not $src) { throw 'La descarga no está completa. Vuelve a intentarlo.' }

        # Si afkore ya está instalado y abierto, se cierra para poder actualizarlo (tu configuración se queda).
        Get-Process pythonw -ErrorAction SilentlyContinue | Where-Object { $_.Path -like "$dir\*" } | Stop-Process -Force
        Start-Sleep -Milliseconds 300
        New-Item -ItemType Directory -Force $dir | Out-Null
        Copy-Item (Join-Path $src.DirectoryName '*') $dir -Recurse -Force

        Write-Host '  [3/3] Creando el acceso directo' -ForegroundColor Gray
        $exe = Join-Path $dir 'runtime\pythonw.exe'
        $pyw = Join-Path $dir 'Afkore.pyw'
        $ico = Join-Path $dir 'assets\afkore.ico'
        $ver = try { (Get-Content (Join-Path $dir 'version.json') -Raw | ConvertFrom-Json).version } catch { '' }
        if (-not $test) {
            $ws = New-Object -ComObject WScript.Shell
            foreach ($lnk in @(
                    (Join-Path ([Environment]::GetFolderPath('Programs')) 'afkore.lnk'),
                    (Join-Path ([Environment]::GetFolderPath('Desktop')) 'afkore.lnk'))) {
                $s = $ws.CreateShortcut($lnk)
                $s.TargetPath = $exe; $s.Arguments = "`"$pyw`""; $s.WorkingDirectory = $dir
                $s.IconLocation = $ico; $s.Description = 'afkore'; $s.Save()
            }
            # Para que salga en Configuración > Aplicaciones y se pueda desinstalar desde ahí.
            $d = $dir.Replace("'", "''")
            $un = "Get-Process pythonw -EA 0 | ? { `$_.Path -like '$d\*' } | Stop-Process -Force; Start-Sleep 1; " +
                  "Remove-Item -LiteralPath '$d' -Recurse -Force -EA 0; " +
                  "Remove-Item -LiteralPath ([Environment]::GetFolderPath('Programs')+'\afkore.lnk'),([Environment]::GetFolderPath('Desktop')+'\afkore.lnk') -Force -EA 0; " +
                  "Remove-Item 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\afkore' -Force -EA 0"
            $key = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\afkore'
            New-Item $key -Force | Out-Null
            $props = @{ DisplayName = 'afkore'; DisplayIcon = $ico; Publisher = 'cyniclar_'; DisplayVersion = $ver
                        InstallLocation = $dir; NoModify = 1; NoRepair = 1
                        UninstallString = "powershell.exe -NoProfile -WindowStyle Hidden -Command `"$un`"" }
            foreach ($k in $props.Keys) { New-ItemProperty $key -Name $k -Value $props[$k] -Force | Out-Null }
            Start-Process $exe -ArgumentList "`"$pyw`"" -WorkingDirectory $dir
        }

        Write-Host ''
        Write-Host "  Listo. afkore $ver se está abriendo." -ForegroundColor Green
        Write-Host '  La próxima vez búscala en el menú Inicio o en el escritorio.' -ForegroundColor Gray
        Start-Sleep -Seconds 3
    }
    catch {
        Write-Host ''
        Write-Host "  No se pudo instalar: $($_.Exception.Message)" -ForegroundColor Red
        Write-Host '  Prueba otra vez o descarga el .zip desde la página.' -ForegroundColor Gray
        if (-not $test) { Read-Host '  Pulsa Enter para cerrar' | Out-Null }
    }
    finally { Remove-Item -LiteralPath $tmp -Recurse -Force -ErrorAction SilentlyContinue }
}
