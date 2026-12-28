# Asistan -> Tavren klasor gecisi. Uygulama KAPALIYKEN, elle calistirilir.
#
#   powershell -ExecutionPolicy Bypass -File "...\Asistan\Kod\paketleme\tavren_gecis.ps1"
#   powershell -ExecutionPolicy Bypass -File "...\Tavren\Kod\paketleme\tavren_gecis.ps1" -GeriAl
#
# Hicbir sey silinmez: her adim bir tasima ya da yeni olusturma olarak gunluge yazilir
# (%USERPROFILE%\Tavren_gecis\gunluk.txt); -GeriAl bunlari ters sirayla geri alir.
# Kasalara (Sunucu\Kasalar) dokunulmaz. Mesajlar PowerShell 5.1 icin ASCII yazildi.
[CmdletBinding()]
param(
    [switch]$GeriAl,
    # Asagidakiler yalnizca deneme icin; gercek gecis varsayilanlarla calisir.
    [string]$Kok = '',
    [string]$AppData = $env:APPDATA,
    [string]$LocalAppData = $env:LOCALAPPDATA,
    [string]$Profil = $env:USERPROFILE,
    [switch]$DerlemeAtla
)
$ErrorActionPreference = 'Stop'
# PowerShell 5.1: $PSScriptRoot param varsayilaninda bos gelir.
if (-not $Kok) { $Kok = Split-Path -Parent (Split-Path -Parent $PSScriptRoot) }

$Ust = Split-Path -Parent $Kok
$EskiKok = Join-Path $Ust 'Asistan'
$YeniKok = Join-Path $Ust 'Tavren'
$Yedek = Join-Path $Profil 'Tavren_gecis'
$Gunluk = Join-Path $Yedek 'gunluk.txt'
# Calisilan klasor tasinacak klasorun icindeyse Windows tasimaya izin vermez.
Set-Location -LiteralPath $Profil
[Environment]::CurrentDirectory = $Profil

function Stop-Gecis([string]$mesaj) { Write-Host "DURDU: $mesaj" -ForegroundColor Red; exit 1 }

function Test-Calisiyor {
    $kokler = @($EskiKok, $YeniKok, (Join-Path $AppData 'Asistan'), (Join-Path $AppData 'Tavren'))
    Get-CimInstance Win32_Process | Where-Object {
        $p = $_
        $p.ProcessId -ne $PID -and $p.Name -match '^(python|pythonw|asistan|tavren|asistan-yonetim|Asistan Paneli|Tavren Paneli)(\.exe)?$' -and
        @($kokler | Where-Object { "$($p.ExecutablePath) $($p.CommandLine)".IndexOf("$_\", [StringComparison]::OrdinalIgnoreCase) -ge 0 }).Count -gt 0
    }
}

function Add-Kayit([string]$tur, [string]$a, [string]$b) {
    Add-Content -LiteralPath $Gunluk -Value "$tur|$a|$b" -Encoding UTF8
}

function Move-Kayitli([string]$kaynak, [string]$hedef) {
    if (-not (Test-Path -LiteralPath $kaynak)) { return }
    if (Test-Path -LiteralPath $hedef) { throw "Hedef zaten var: $hedef" }
    # Move-Item degil: klasor kilitliyse yarim kopyalamaz, hata verir.
    if (Test-Path -LiteralPath $kaynak -PathType Container) { [IO.Directory]::Move($kaynak, $hedef) }
    else { [IO.File]::Move($kaynak, $hedef) }
    Add-Kayit 'tasi' $kaynak $hedef
    Write-Host "  $kaynak -> $hedef"
}

function Invoke-Arac([string]$program, [string[]]$arguman) {
    & $program @arguman
    if ($LASTEXITCODE -ne 0) { throw "Komut basarisiz ($LASTEXITCODE): $program $($arguman -join ' ')" }
}

function Repair-Calismalar([string]$kokYolu) {
    # Depo klasoru tasininca ek git calisma kopyalarinin baglantisi kopar; yol vermeden calistirinca onarilir.
    if (-not (Get-Command git -ErrorAction SilentlyContinue)) { return }
    & git -C $kokYolu worktree repair
    if ($LASTEXITCODE -ne 0) { Write-Warning "git worktree repair basarisiz: $kokYolu" }
}

$calisan = @(Test-Calisiyor)
if ($calisan.Count -gt 0) {
    $calisan | ForEach-Object { Write-Host "  pid $($_.ProcessId): $($_.Name)" }
    Stop-Gecis 'Uygulama acik. Tepsiden Cikis ile kapatip yeniden calistir.'
}

# ------------------------------------------------------------------ geri alma
if ($GeriAl) {
    if (-not (Test-Path -LiteralPath $Gunluk)) { Stop-Gecis "Geri alinacak gunluk yok: $Gunluk" }
    $satirlar = @(Get-Content -LiteralPath $Gunluk -Encoding UTF8 | Where-Object { $_ })
    $cop = Join-Path $Yedek ("geri_alinan_" + (Get-Date -Format 'yyyyMMdd_HHmmss'))
    New-Item -ItemType Directory -Path $cop | Out-Null
    for ($i = $satirlar.Count - 1; $i -ge 0; $i--) {
        $tur, $a, $b = $satirlar[$i].Split('|')
        if ($tur -eq 'tasi') { $kaynak = $b; $hedef = $a }
        else { $kaynak = $a; $hedef = Join-Path $cop "$i-$(Split-Path -Leaf $a)" }  # olusturulan: silinmez, kenara alinir
        if (Test-Path -LiteralPath $kaynak) {
            if (Test-Path -LiteralPath $kaynak -PathType Container) { [IO.Directory]::Move($kaynak, $hedef) }
            else { [IO.File]::Move($kaynak, $hedef) }
            Write-Host "  $kaynak -> $hedef"
        }
        # Yarida kalirsa kaldigi yerden surebilsin.
        Set-Content -LiteralPath $Gunluk -Value @($satirlar | Select-Object -First $i) -Encoding UTF8
    }
    Remove-Item -LiteralPath $Gunluk -Confirm:$false
    Repair-Calismalar $EskiKok
    Write-Host "Geri alindi. Kod hala yeni adlarla: eski ortamla calismasi icin git'te de geri don:" -ForegroundColor Yellow
    Write-Host "  git -C `"$EskiKok`" reset --keep 859e4c9"
    exit 0
}

# ------------------------------------------------------------------ denetimler (hicbir sey degismeden)
if ((Split-Path -Leaf $Kok) -ne 'Asistan') { Stop-Gecis "Beklenen klasor adi Asistan, bulunan: $Kok" }
if (Test-Path -LiteralPath $Gunluk) { Stop-Gecis "Onceki bir gecis gunlugu var ($Gunluk). Once -GeriAl ile geri al." }
if (-not (Test-Path -LiteralPath (Join-Path $Kok 'Kod\tavren\__init__.py'))) {
    Stop-Gecis "Kod\tavren yok. Once dali al:  git -C `"$Kok`" merge --ff-only Tavren_Klasor_Adlari"
}
$veri = @(
    @((Join-Path $AppData 'Asistan'), (Join-Path $AppData 'Tavren')),
    @((Join-Path $LocalAppData 'Asistan'), (Join-Path $LocalAppData 'Tavren')),
    @((Join-Path $Profil '.asistan'), (Join-Path $Profil '.tavren'))
)
foreach ($hedef in @($YeniKok, (Join-Path $Kok 'Kod\.venv_eski'), (Join-Path $Kok 'Builds\Tavren Paneli_eski'))) {
    if (Test-Path -LiteralPath $hedef) { Stop-Gecis "Zaten var: $hedef" }
}
foreach ($c in $veri) {
    if ((Test-Path -LiteralPath $c[0]) -and (Test-Path -LiteralPath $c[1])) { Stop-Gecis "Iki klasor de var: $($c[0]) ve $($c[1])" }
}
$venv = Join-Path $Kok 'Kod\.venv'
$py = Join-Path $venv 'Scripts\python.exe'
if (-not (Test-Path -LiteralPath $py)) { Stop-Gecis "Sanal ortam yok: $py" }
$temel = (Get-Content -LiteralPath (Join-Path $venv 'pyvenv.cfg') | Where-Object { $_ -match '^home\s*=' }) -replace '^home\s*=\s*', ''
$temelPy = Join-Path $temel.Trim() 'python.exe'
if (-not (Test-Path -LiteralPath $temelPy)) { Stop-Gecis "Temel Python bulunamadi: $temelPy" }

New-Item -ItemType Directory -Force -Path $Yedek | Out-Null
$paketler = Join-Path $Yedek 'paketler.txt'
$liste = & $py -m pip freeze --exclude-editable
if ($LASTEXITCODE -ne 0) { Stop-Gecis 'Paket listesi alinamadi (pip freeze).' }
[IO.File]::WriteAllLines($paketler, [string[]]@($liste))  # bos listede de dosya olussun

try {
    Write-Host '1) Proje klasoru'
    # Ilk tasima: klasoru tutan bir pencere/editor varsa burada durur ve hicbir sey degismemis olur.
    Move-Kayitli $Kok $YeniKok
    Repair-Calismalar $YeniKok

    Write-Host '2) Eski paket artiklari'
    Move-Kayitli (Join-Path $YeniKok 'Kod\asistan') (Join-Path $Yedek 'Kod_asistan_artik')
    Move-Kayitli (Join-Path $YeniKok 'Kod\asistan.egg-info') (Join-Path $Yedek 'egg-info')

    Write-Host '3) Sanal ortam (internet gerekebilir, birkac dakika)'
    $venv = Join-Path $YeniKok 'Kod\.venv'
    Move-Kayitli $venv "${venv}_eski"
    Add-Kayit 'olustur' $venv ''
    Invoke-Arac $temelPy @('-m', 'venv', $venv)
    $py = Join-Path $venv 'Scripts\python.exe'
    Invoke-Arac $py @('-m', 'pip', 'install', '-q', '--disable-pip-version-check', '-r', $paketler)
    Invoke-Arac $py @('-m', 'pip', 'install', '-q', '--disable-pip-version-check', '--no-deps', '-e', (Join-Path $YeniKok 'Kod'))
    Invoke-Arac $py @('-c', 'import asistan, tavren.istemciler.cli')

    Write-Host '4) Yonetim paneli exe''si'
    $exeKlasoru = Join-Path $YeniKok 'Builds\Tavren Paneli'
    $exe = Join-Path $exeKlasoru 'Tavren Paneli.exe'
    if (-not $DerlemeAtla) {
        if (-not (Test-Path -LiteralPath $exeKlasoru)) { Add-Kayit 'olustur' $exeKlasoru '' }
        Invoke-Arac $py @((Join-Path $YeniKok 'Kod\paketleme\exe_derle.py'))
    }
    Move-Kayitli (Join-Path $YeniKok 'Builds\Asistan Paneli') (Join-Path $YeniKok 'Builds\Tavren Paneli_eski')

    Write-Host '5) Ayar, gunluk ve ses klasorleri'
    foreach ($c in $veri) { Move-Kayitli $c[0] $c[1] }

    Write-Host '6) Oturum acilisi kisayolu'
    $baslangic = Join-Path $AppData 'Microsoft\Windows\Start Menu\Programs\Startup'
    $eskiLnk = Join-Path $baslangic 'Asistan Yonetim.lnk'
    $yeniLnk = Join-Path $baslangic 'Tavren Yonetim.lnk'
    $vardi = @($eskiLnk, $yeniLnk | Where-Object { Test-Path -LiteralPath $_ })
    if ($vardi.Count -gt 0) {
        Move-Kayitli $eskiLnk (Join-Path $Yedek 'Asistan Yonetim.lnk')
        Move-Kayitli $yeniLnk (Join-Path $Yedek 'Tavren Yonetim.lnk')
        $kapi = Join-Path $AppData 'Tavren\kapi'
        $k = (New-Object -ComObject WScript.Shell).CreateShortcut($yeniLnk)
        if (Test-Path -LiteralPath $exe) {
            $k.TargetPath = $exe
            $k.Arguments = "--tarayicisiz --klasor `"$kapi`""
        } else {
            $k.TargetPath = Join-Path $venv 'Scripts\pythonw.exe'
            $k.Arguments = "-m tavren yonetim baslat --tarayicisiz --klasor `"$kapi`""
        }
        $k.WorkingDirectory = $kapi
        $k.WindowStyle = 7
        $k.Description = 'Tavren yonetim paneli (penceresiz)'
        Add-Kayit 'olustur' $yeniLnk ''
        $k.Save()
    } else { Write-Host '  kisayol yoktu, olusturulmadi' }

    Write-Host '7) Claude Code proje hafizasi (kopyalanir)'
    $projeler = Join-Path $Profil '.claude\projects'
    $eskiAd = $EskiKok -replace '[^A-Za-z0-9]', '-'
    $yeniAd = $YeniKok -replace '[^A-Za-z0-9]', '-'
    $eskiHafiza = Join-Path $projeler "$eskiAd\memory"
    $yeniProje = Join-Path $projeler $yeniAd
    if ((Test-Path -LiteralPath $eskiHafiza) -and -not (Test-Path -LiteralPath (Join-Path $yeniProje 'memory'))) {
        New-Item -ItemType Directory -Force -Path $yeniProje | Out-Null
        Add-Kayit 'olustur' (Join-Path $yeniProje 'memory') ''
        Copy-Item -LiteralPath $eskiHafiza -Destination (Join-Path $yeniProje 'memory') -Recurse
    }
}
catch {
    Write-Host "HATA: $($_.Exception.Message)" -ForegroundColor Red
    Write-Host "Yapilan adimlari geri almak icin:"
    $betik = if (Test-Path -LiteralPath $YeniKok) { $YeniKok } else { $EskiKok }
    Write-Host "  powershell -ExecutionPolicy Bypass -File `"$betik\Kod\paketleme\tavren_gecis.ps1`" -GeriAl"
    exit 1
}

Write-Host "Bitti. Yeni klasor: $YeniKok" -ForegroundColor Green
Write-Host "Baslat: Builds\Tavren Paneli\Tavren Paneli.exe"
Write-Host "Her sey calisiyorsa sonra silebilirsin: Kod\.venv_eski, Builds\Tavren Paneli_eski, $Yedek"
