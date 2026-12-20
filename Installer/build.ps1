# ساخت فایل نصبی TTA Accounting (روی ویندوز اجرا شود)
#
# پیش‌نیاز: فقط Inno Setup 6 (https://jrsoftware.org/isdl.php) نصب باشد. پایتون لازم نیست؛
# این اسکریپت یک پایتون قابل‌حمل (embeddable) دانلود می‌کند و کتابخانه‌ها را داخل آن می‌ریزد،
# تا کاربر نهایی چیزی نصب نکند. فایل‌های برنامه به‌صورت .py می‌مانند تا «بروزرسانی» کار کند.
#
# اجرا (داخل پوشه installer):
#     powershell -ExecutionPolicy Bypass -File .\build.ps1
# خروجی: ..\dist\TTA-Accounting-Setup-<نسخه>.exe

$ErrorActionPreference = "Stop"
$PyVersion = "3.12.8"
$Here  = Split-Path -Parent $MyInvocation.MyCommand.Path
$Root  = Split-Path -Parent $Here                 # پوشه برنامه (کنار accounting_app.py)
$Build = Join-Path $Here "build"
$App   = Join-Path $Build "app"
$PyDir = Join-Path $App "python"

if (-not (Test-Path (Join-Path $Root "accounting_app.py"))) { throw "accounting_app.py پیدا نشد؛ پوشه installer باید داخل پوشه برنامه باشد." }

# نسخه برنامه از version.py
$ver = (Select-String -Path (Join-Path $Root "version.py") -Pattern 'APP_VERSION\s*=\s*"([^"]+)"').Matches[0].Groups[1].Value
Write-Host "نسخه برنامه: $ver"

# 1) پاک‌سازی و آماده‌سازی
if (Test-Path $Build) { Remove-Item $Build -Recurse -Force }
New-Item -ItemType Directory -Path $PyDir -Force | Out-Null
$cache = Join-Path $Here "cache"
New-Item -ItemType Directory -Path $cache -Force | Out-Null

# 2) پایتون قابل‌حمل
$zip = Join-Path $cache "python-$PyVersion-embed-amd64.zip"
if (-not (Test-Path $zip)) {
    Write-Host "دانلود پایتون $PyVersion ..."
    Invoke-WebRequest "https://www.python.org/ftp/python/$PyVersion/python-$PyVersion-embed-amd64.zip" -OutFile $zip
}
Expand-Archive $zip -DestinationPath $PyDir -Force

# فعال‌کردن site-packages و اضافه‌کردن پوشه برنامه به مسیر ماژول‌ها (فایل ._pth)
$pth = Get-ChildItem $PyDir -Filter "python*._pth" | Select-Object -First 1
$lines = Get-Content $pth.FullName | ForEach-Object { if ($_ -match '^\s*#\s*import site') { 'import site' } else { $_ } }
$lines += ".."
Set-Content -Path $pth.FullName -Value $lines -Encoding ascii

# 3) pip و کتابخانه‌ها
$getpip = Join-Path $cache "get-pip.py"
if (-not (Test-Path $getpip)) { Invoke-WebRequest "https://bootstrap.pypa.io/get-pip.py" -OutFile $getpip }
$py = Join-Path $PyDir "python.exe"
& $py $getpip --no-warn-script-location
if ($LASTEXITCODE) { throw "نصب pip ناموفق بود" }
& $py -m pip install --no-warn-script-location -r (Join-Path $Here "requirements.txt")
if ($LASTEXITCODE) { throw "نصب کتابخانه‌ها ناموفق بود" }

# 4) فایل‌های برنامه (بدون دیتابیس، تنظیمات و توکن، و بدون پوشه‌های ساخت)
$skipDirs = @("installer", "dist", "Arvin Files", "sync_backups", ".sync_staging", "update_backups", "__pycache__", ".git", ".github")
Get-ChildItem $Root -Force | Where-Object {
    $skipDirs -notcontains $_.Name -and $_.Name -notmatch '^\.' -and
    $_.Name -notmatch '\.(db|db-wal|db-shm|db-journal|pyc|md)$' -and
    $_.Name -notin @("sync_config.json", "update_config.json")
} | ForEach-Object { Copy-Item $_.FullName -Destination $App -Recurse -Force }
Get-ChildItem $App -Recurse -Directory -Filter "__pycache__" | Where-Object { $_.FullName -notlike "$PyDir*" } | Remove-Item -Recurse -Force

# 5) تست سریع: ماژول‌ها بدون خطا import می‌شوند؟
$env:QT_QPA_PLATFORM = "offscreen"
& $py -c "import sys; sys.path.insert(0, r'$App'); import PySide6.QtWidgets, jdatetime, cryptography, requests, openpyxl; import config, utils, theme, updater, version; print('import OK', version.APP_VERSION)"
if ($LASTEXITCODE) { throw "تست import ناموفق بود" }

# 6) ساخت فایل نصبی
$iscc = @("${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe", "$env:ProgramFiles\Inno Setup 6\ISCC.exe",
          "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe") | Where-Object { Test-Path $_ } | Select-Object -First 1
if (-not $iscc) { throw "Inno Setup 6 نصب نیست: https://jrsoftware.org/isdl.php" }
& $iscc "/DAppVersion=$ver" (Join-Path $Here "installer.iss")
if ($LASTEXITCODE) { throw "ساخت فایل نصبی ناموفق بود" }
Write-Host "`nآماده شد: $(Join-Path $Root "dist")"
