Set WshShell = CreateObject("WScript.Shell")
Set FSO = CreateObject("Scripting.FileSystemObject")
AppDir = FSO.GetParentFolderName(WScript.ScriptFullName)
LocalApp = WshShell.ExpandEnvironmentStrings("%LOCALAPPDATA%")

VenvPy = AppDir & "\.venv\Scripts\pythonw.exe"
RuntimePy = AppDir & "\runtime\pythonw.exe"
LocalPy = LocalApp & "\Python\pythoncore-3.15-64\pythonw.exe"

If FSO.FileExists(RuntimePy) Then
    PyExe = RuntimePy
    RunArgs = " -I """ & AppDir & "\NeuroLab.py"""
ElseIf FSO.FileExists(VenvPy) Then
    PyExe = VenvPy
    RunArgs = " """ & AppDir & "\NeuroLab.py"""
ElseIf FSO.FileExists(LocalPy) Then
    PyExe = LocalPy
    RunArgs = " """ & AppDir & "\NeuroLab.py"""
Else
    PyExe = "pythonw.exe"
    RunArgs = " """ & AppDir & "\NeuroLab.py"""
End If

WshShell.CurrentDirectory = AppDir
WshShell.Run """" & PyExe & """" & RunArgs, 0, False
