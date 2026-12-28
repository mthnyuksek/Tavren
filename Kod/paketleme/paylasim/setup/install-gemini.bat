@echo off
rem Tavren: Gemini CLI yoksa npm ile kurar (istege bagli: yalnizca bu baglantiyi kullanacaksan).
rem Kaynak: https://github.com/google-gemini/gemini-cli
setlocal
title Tavren - Gemini CLI

where gemini >nul 2>nul && goto zaten
where npm >nul 2>nul || goto node
call node -e "process.exit(Number(process.versions.node.split('.')[0]) < 20)" >nul 2>nul || goto node
echo Gemini CLI kurulacak (npm paketi: @google/gemini-cli). Internet gerekir.
echo.
call npm install -g @google/gemini-cli
if errorlevel 1 goto hata
where gemini >nul 2>nul || goto yolyok
echo.
echo Gemini CLI hazir.
goto giris

:zaten
echo Gemini CLI zaten kurulu, kurulum atlandi.
call gemini --version

:giris
echo.
echo SIRADAKI ADIM: API anahtari (bir kez)
echo Google, bireysel hesaplarin girisini Gemini CLI'da kapatti; Tavren API anahtari ister.
echo   1. https://aistudio.google.com/app/apikey  adresinden anahtar al.
echo   2. Baslat'a "ortam degiskenleri" yaz, "Hesabiniz icin ortam degiskenlerini duzenleyin".
echo   3. Yeni: ad GEMINI_API_KEY, deger anahtarin. Anahtari baska yere yazma.
echo.
echo NOT: Tavren'in Gemini CLI baglantisi henuz gercek bir hesapla denenmedi.
echo.
echo Sonra: Tavren'de Ayarlar - Modeller'den bu baglantiyi ve bir model sec.
echo Tavren zaten acikti ise saatin yanindaki simgeden Cikis de ve yeniden ac.
goto son

:node
echo Node.js 20 ya da yenisi gerekiyor ve bu bilgisayarda bulunamadi.
echo Elle kur:  https://nodejs.org/en/download   (Windows Installer, .msi)
echo Kurunca bu dosyayi yeniden calistir.
goto son

:yolyok
echo.
echo Kurulum bitti ama "gemini" komutu bu pencerede bulunamadi.
echo Bu pencereyi kapatip dosyayi yeniden calistir; yine olmazsa bilgisayari yeniden baslat.
goto son

:hata
echo.
echo KURULUM TAMAMLANAMADI. Yukaridaki hata mesajina bak.
echo Internet baglantini kontrol edip bu dosyayi tekrar calistir.
echo Resmi sayfa: https://github.com/google-gemini/gemini-cli

:son
echo.
pause
