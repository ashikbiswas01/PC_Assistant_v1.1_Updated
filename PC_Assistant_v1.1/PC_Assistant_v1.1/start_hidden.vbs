' PC Assistant — optional launcher
' Default behavior: CMD window stays VISIBLE.
' Hide/show only from dashboard RED "CMD HIDE / CMD SHOW" button.
' (Do not auto-hide. python.exe is used so a console exists for the toggle.)
Option Explicit
Dim sh, fso, appDir, py, mainPy
Set sh = CreateObject("WScript.Shell")
Set fso = CreateObject("Scripting.FileSystemObject")

appDir = fso.GetParentFolderName(WScript.ScriptFullName)
sh.CurrentDirectory = appDir

py = appDir & "\venv\Scripts\python.exe"
mainPy = appDir & "\main.py"

If Not fso.FileExists(mainPy) Then
  MsgBox "main.py not found in:" & vbCrLf & appDir, 16, "PC Assistant"
  WScript.Quit 1
End If

If fso.FileExists(py) Then
  ' WindowStyle 1 = normal/visible console (NOT 0 = hidden)
  sh.Run """" & py & """ """ & mainPy & """", 1, False
Else
  MsgBox "Python venv missing. Run setup.bat first.", 16, "PC Assistant"
  WScript.Quit 1
End If
