' Developer X / Shadow Hosting — _run_srv.bat কে কনসোল উইন্ডো ছাড়া (হিডেন) চালায়
' Task Scheduler / Startup থেকে এটাই ব্যবহার করো, সরাসরি .bat নয় —
' নাহলে প্রতি বার একটা কালো cmd উইন্ডো খুলে-বন্ধ (flash) হয়।
Set fso = CreateObject("Scripting.FileSystemObject")
Set ws = CreateObject("Wscript.Shell")
d = fso.GetParentFolderName(WScript.ScriptFullName)
ws.Run """" & d & "\_run_srv.bat""", 0, False
