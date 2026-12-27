' Developer X — _guard_run.bat কে কনসোল উইন্ডো ছাড়া (হিডেন) চালায়
' DevXGuard টাস্কের action হবে: wscript.exe //B //Nologo "D:\...\_guard_hidden.vbs"
Set fso = CreateObject("Scripting.FileSystemObject")
Set ws = CreateObject("Wscript.Shell")
d = fso.GetParentFolderName(WScript.ScriptFullName)
ws.Run """" & d & "\_guard_run.bat""", 0, False
