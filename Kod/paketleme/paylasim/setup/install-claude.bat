@echo off
rem Tavren: Claude Code yoksa Anthropic'in resmi kurulum betigiyle kurar.
rem Komut: https://code.claude.com/docs/en/setup  (Windows CMD)
setlocal
title Tavren - Claude Code

set "CLAUDE_KLASOR=%USERPROFILE%\.local\bin"
where claude >nul 2>nul && goto zaten
if exist "%CLAUDE_KLASOR%\claude.exe" (
  echo Claude Code kurulu ama Windows onu henuz bulamiyor; yolu ekliyorum.
  goto yol
)

where curl >nul 2>nul || goto elle
echo Claude Code kurulacak (kaynak: claude.ai, Anthropic). Internet gerekir.
echo.
set "KURUCU=%TEMP%\claude-kur-%RANDOM%%RANDOM%.cmd"
call curl -fsSL https://claude.ai/install.cmd -o "%KURUCU%"
if errorlevel 1 goto hata
call "%KURUCU%"
set "SONUC=%ERRORLEVEL%"
del "%KURUCU%" >nul 2>nul
if not "%SONUC%"=="0" goto hata
if not exist "%CLAUDE_KLASOR%\claude.exe" goto hata

:yol
rem Kullanici PATH'ine (yalnizca senin hesabin) Claude klasorunu ekler; var olanlar korunur.
rem SetEnvironmentVariable satiri Windows'a "PATH degisti" haberini yollar; bir sey yazmaz.
call powershell -NoProfile -Command "$k = Join-Path $env:USERPROFILE '.local\bin'; $r = Get-Item 'HKCU:\Environment'; $p = [string]$r.GetValue('Path', '', 'DoNotExpandEnvironmentNames'); if (($p -split ';' | ForEach-Object { [Environment]::ExpandEnvironmentVariables($_).TrimEnd('\') }) -notcontains $k) { Set-ItemProperty 'HKCU:\Environment' -Name Path -Type ExpandString -Value ((@($p.TrimEnd(';'), $k) | Where-Object { $_ }) -join ';'); [Environment]::SetEnvironmentVariable('ASISTAN_YOL_YENILE', $null, 'User') }"
if errorlevel 1 goto yolhata
echo.
echo Claude Code hazir.
goto giris

:zaten
echo Claude Code zaten kurulu, kurulum atlandi.
call claude --version

:giris
echo.
echo SIRADAKI ADIM: giris yap (bir kez)
echo   1. Bu pencereyi kapat.
echo   2. Baslat menusune "cmd" yaz, "Komut Istemi"ni ac.
echo   3. claude  yazip Enter'a bas.
echo   4. Acilan tarayicida Claude hesabinla giris yap ve izin ver.
echo      Giris sonrasi pencereyi kapatabilirsin.
echo.
echo NOT: Claude Code icin ucretli bir Claude aboneligi (Pro, Max, Team...) ya da
echo Anthropic Console hesabi gerekir. Ucretsiz claude.ai plani yetmez.
echo.
echo Giristen sonra: Tavren.exe (ya da baslat.bat) dosyasina cift tikla.
echo Tavren zaten acikti ise saatin yanindaki simgeden Cikis de ve yeniden ac.
goto son

:yolhata
echo.
echo Claude Code kuruldu ama klasoru PATH'e eklenemedi.
echo Elle ekle: Baslat'a "ortam degiskenleri" yaz, "Hesabiniz icin ortam degiskenlerini
echo duzenleyin", Path - Duzenle - Yeni:  %CLAUDE_KLASOR%
goto son

:elle
echo Bu bilgisayarda "curl" yok. Elle kurulum: https://code.claude.com/docs/en/setup
goto son

:hata
echo.
echo KURULUM TAMAMLANAMADI. Yukaridaki hata mesajina bak.
echo Internet baglantini kontrol edip bu dosyayi tekrar calistir.
echo Resmi kurulum sayfasi: https://code.claude.com/docs/en/setup

:son
echo.
pause
