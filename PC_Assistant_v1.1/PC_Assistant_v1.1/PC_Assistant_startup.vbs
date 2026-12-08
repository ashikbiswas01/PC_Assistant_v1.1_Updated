' PC Assistant — Windows Startup launcher (relative paths only)
' Generated for distribution — never use hardcoded C:\ paths
Option Explicit
Dim sh, fso, appDir, py, mainPy
Set sh = CreateObject("WScript.Shell")
Set fso = CreateObject("Scripting.FileSystemObject")

appDir = fso.GetParentFolderName(WScript.ScriptFullName)
sh.CurrentDirectory = appDir

py = appDir & "\venv\Scripts\python.exe"
mainPy = appDir & "\main.py"

If Not fso.FileExists(mainPy) Then
  WScript.Quit 1
End If

If fso.FileExists(py) Then
  ' WindowStyle 1 = normal visible console
  sh.Run """" & py & """ """ & mainPy & """", 1, False
End If
