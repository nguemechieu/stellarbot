Unicode true
RequestExecutionLevel user
SetCompressor /SOLID lzma

!ifndef VERSION
  !error "VERSION is required"
!endif
!ifndef PAYLOAD
  !error "PAYLOAD is required"
!endif
!ifndef OUTPUT
  !error "OUTPUT is required"
!endif

!ifndef UNINSTALL_FILES
  !error "UNINSTALL_FILES is required"
!endif

Name "StellarBot ${VERSION} (unsigned candidate)"
OutFile "${OUTPUT}"
InstallDir "$LOCALAPPDATA\StellarBot\candidates\${VERSION}"
Page instfiles
UninstPage instfiles

; Never honor an arbitrary /D path: the uninstaller owns only this version's payload.
Function .onInit
  SetShellVarContext current
  StrCpy $INSTDIR "$LOCALAPPDATA\StellarBot\candidates\${VERSION}"
  IfFileExists "$INSTDIR\*.*" 0 done
    MessageBox MB_OK|MB_ICONSTOP "This candidate already exists; uninstall it first." /SD IDOK
    SetErrorLevel 2
    Quit
  done:
FunctionEnd

Section "Install"
  SetShellVarContext current
  SetOutPath "$INSTDIR"
  File /r "${PAYLOAD}\*"
  WriteUninstaller "$INSTDIR\Uninstall.exe"
  ; Keep the working directory outside the version payload, so uninstall
  ; cannot remove user-created files or the application's data.
  CreateDirectory "$LOCALAPPDATA\StellarBot\data"
  SetOutPath "$LOCALAPPDATA\StellarBot\data"
  CreateDirectory "$SMPROGRAMS\StellarBot"
  CreateShortcut "$SMPROGRAMS\StellarBot\StellarBot ${VERSION}.lnk" "$INSTDIR\StellarBot.exe"
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\StellarBot-${VERSION}" "DisplayName" "StellarBot ${VERSION} (unsigned candidate)"
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\StellarBot-${VERSION}" "DisplayVersion" "${VERSION}"
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\StellarBot-${VERSION}" "UninstallString" '$\"$INSTDIR\Uninstall.exe$\"'
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\StellarBot-${VERSION}" "InstallLocation" "$INSTDIR"
SectionEnd

Section "Uninstall"
  SetShellVarContext current
  StrCpy $INSTDIR "$LOCALAPPDATA\StellarBot\candidates\${VERSION}"
  Delete "$SMPROGRAMS\StellarBot\StellarBot ${VERSION}.lnk"
  RMDir "$SMPROGRAMS\StellarBot"
  DeleteRegKey HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\StellarBot-${VERSION}"
  ; Remove only the fixed, isolated candidate payload; data and vault are untouched.
  !include "${UNINSTALL_FILES}"
  Delete "$INSTDIR\Uninstall.exe"
  RMDir "$INSTDIR"
SectionEnd
