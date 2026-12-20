; اسکریپت Inno Setup برای ساخت فایل نصبی «TTA Accounting»
; مسیر پیش‌فرض نصب: C:\TTA Accounting  (کاربر در مرحله انتخاب مسیر می‌تواند عوضش کند)
; build.ps1 قبل از این، پوشه build\app را (پایتون همراه برنامه + فایل‌های برنامه) آماده می‌کند.

#ifndef AppVersion
  #define AppVersion "1.2"
#endif
; نام میانبرها: حسابداری تجربه تجارت آروین V.1.2
#define AppShortcut "حسابداری تجربه تجارت آروین V." + AppVersion

[Setup]
AppId={{B3F1D2A4-6C7E-4E8B-9A15-2F0C5D7E8A31}
AppName=TTA Accounting
AppVersion={#AppVersion}
AppPublisher=Arvin Trade Experience
DefaultDirName=C:\TTA Accounting
DefaultGroupName=TTA Accounting
DisableProgramGroupPage=yes
PrivilegesRequired=admin
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=..\dist
OutputBaseFilename=TTA-Accounting-Setup-{#AppVersion}
SetupIconFile=app.ico
UninstallDisplayIcon={app}\app.ico
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
CloseApplications=yes

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; GroupDescription: "Shortcuts:"

[Dirs]
; برنامه دیتابیس و فایل‌ها را کنار خودش می‌نویسد و بروزرسانی فایل‌ها را عوض می‌کند؛ پس کاربر عادی هم باید بتواند بنویسد
Name: "{app}"; Permissions: users-modify

[Files]
; دیتابیس و تنظیمات کاربر داخل نصب‌کننده نیستند، پس نصب مجدد/ارتقا هیچ‌وقت چیزی از اطلاعات را پاک نمی‌کند
Source: "build\app\*"; DestDir: "{app}"; Flags: recursesubdirs createallsubdirs ignoreversion
Source: "app.ico"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{autoprograms}\{#AppShortcut}"; Filename: "{app}\python\pythonw.exe"; Parameters: """{app}\accounting_app.py"""; WorkingDir: "{app}"; IconFilename: "{app}\app.ico"
Name: "{autodesktop}\{#AppShortcut}"; Filename: "{app}\python\pythonw.exe"; Parameters: """{app}\accounting_app.py"""; WorkingDir: "{app}"; IconFilename: "{app}\app.ico"; Tasks: desktopicon

[Run]
Filename: "{app}\python\pythonw.exe"; Parameters: """{app}\accounting_app.py"""; WorkingDir: "{app}"; Description: "Launch TTA Accounting"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
; فقط فایل‌های موقت پایتون پاک می‌شوند؛ دیتابیس، Arvin Files، sync_config.json و پشتیبان‌ها عمداً باقی می‌مانند
Type: filesandordirs; Name: "{app}\__pycache__"
Type: filesandordirs; Name: "{app}\python"
