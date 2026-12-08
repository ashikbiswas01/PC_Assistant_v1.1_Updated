' ============================================================
'  Ashik's Project — Reliable Launcher (v1.1)
'  Publisher: Ashik Biswas
'  This is the RECOMMENDED way to start (avoids Notepad issue)
' ============================================================
'  - Never opens main.py with Windows "Open" (Notepad)
'  - Always runs setup.bat or run.bat via cmd.exe
' ============================================================
Option Explicit
Dim sh, fso, appDir, setupBat, runBat, venvPy, mainPy, cmd

Set sh = CreateObject("WScript.Shell")
Set fso = CreateObject("Scripting.FileSystemObject")

appDir = fso.GetParentFolderName(WScript.ScriptFullName)
If Right(appDir, 1) = "\" Then appDir = Left(appDir, Len(appDir) - 1)
sh.CurrentDirectory = appDir

setupBat = appDir & "\setup.bat"
runBat = appDir & "\run.bat"
venvPy = appDir & "\venv\Scripts\python.exe"
mainPy = appDir & "\main.py"

If Not fso.FileExists(mainPy) Then
  MsgBox "main.py not found in:" & vbCrLf & appDir & vbCrLf & vbCrLf & _
         "ZIP theke extract kore je folder-e main.py ache" & vbCrLf & _
         "sei folder theke START_ASSISTANT.vbs chalano.", _
         16, "Ashik's Project"
  WScript.Quit 1
End If

If Not fso.FileExists(setupBat) Or Not fso.FileExists(runBat) Then
  MsgBox "setup.bat / run.bat missing in:" & vbCrLf & appDir & vbCrLf & vbCrLf & _
         "Incomplete extract. Unzip again into one single folder.", _
         16, "Ashik's Project"
  WScript.Quit 1
End If

' First run → setup.bat | later → run.bat
' Use cmd.exe /c so .bat always runs (never ShellExecute on .py)
If Not fso.FileExists(venvPy) Then
  cmd = "cmd.exe /c """ & setupBat & """"
Else
  cmd = "cmd.exe /c """ & runBat & """"
End If

' WindowStyle 1 = normal visible window
sh.Run cmd, 1, False
