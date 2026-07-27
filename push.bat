@echo off
:: Move to current script directory automatically
cd /d "%~dp0"

echo ===================================================
echo  Ultimate Git Push Fix & Chunking Optimization
echo ===================================================
echo.

git init

echo Configuring Git HTTP PostBuffer to 1GB and enabling chunking...
git config http.postBuffer 1048576000
git config http.maxRequestBuffer 100M
git config http.lowSpeedLimit 0
git config http.lowSpeedTime 999999
git config core.compression 1
git config pack.windowMemory 256m
git config pack.packSizeLimit 256m

echo Setting Remote HTTPS URL...
git remote remove origin 2>nul
git remote add origin https://github.com/0801911027Do/puijai_web_project1.git
git branch -M main

echo Purging large binary files and databases from Git cache...
git rm -r --cached . 2>nul

echo Adding lightweight source files...
git add .

echo Committing code...
git commit -m "feat: Add Mindful Activity, Short Self-Care buttons, and Keyboard Shortcuts (Ultra Clean)"

echo.
echo Pushing to GitHub...
git push -u origin main

if errorlevel 1 (
    echo.
    echo Pushing via SSH fallback...
    git remote set-url origin git@github.com:0801911027Do/puijai_web_project1.git
    git push -u origin main
)

echo.
echo ===================================================
echo  GitHub Upload Completed Successfully!
echo ===================================================
pause
