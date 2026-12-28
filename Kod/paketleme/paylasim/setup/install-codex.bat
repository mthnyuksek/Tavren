@echo off
rem Tavren: Codex CLI yoksa npm ile kurar (istege bagli: yalnizca bu baglantiyi kullanacaksan).
rem Kaynak: https://github.com/openai/codex
setlocal
title Tavren - Codex CLI

where codex >nul 2>nul && goto zaten
where npm >nul 2>nul || goto node
echo Codex CLI kurulacak (npm paketi: @openai/codex). Internet gerekir.
echo.
call npm install -g @openai/codex
if errorlevel 1 goto hata
where codex >nul 2>nul || goto yolyok
echo.
echo Codex CLI hazir.
goto giris

:zaten
echo Codex CLI zaten kurulu, kurulum atlandi.
call codex --version

:giris
echo.
echo SIRADAKI ADIM: giris yap (bir kez)
echo   1. Baslat menusune "cmd" yaz, "Komut Istemi"ni ac.
echo   2. codex login  yazip Enter'a bas.
echo   3. Acilan tarayicida ChatGPT hesabinla giris yap.
echo.
echo Sonra: Tavren'de Ayarlar - Modeller'den bu baglantiyi ve bir model sec.
echo Tavren zaten acikti ise saatin yanindaki simgeden Cikis de ve yeniden ac.
goto son

:node
echo Node.js (npm komutu) gerekiyor ve bu bilgisayarda bulunamadi.
echo Elle kur:  https://nodejs.org/en/download   (Windows Installer, .msi)
echo Kurunca bu dosyayi yeniden calistir.
goto son

:yolyok
echo.
echo Kurulum bitti ama "codex" komutu bu pencerede bulunamadi.
echo Bu pencereyi kapatip dosyayi yeniden calistir; yine olmazsa bilgisayari yeniden baslat.
goto son

:hata
echo.
echo KURULUM TAMAMLANAMADI. Yukaridaki hata mesajina bak.
echo Internet baglantini kontrol edip bu dosyayi tekrar calistir.
echo Resmi sayfa: https://github.com/openai/codex

:son
echo.
pause
