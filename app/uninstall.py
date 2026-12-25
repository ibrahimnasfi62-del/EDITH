"""Removes EDITH: its folder, its shortcuts and its entry in Settings > Apps. Windows runs this from Settings > Apps > EDITH > Uninstall."""
import ctypes
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
SAY = ctypes.windll.user32.MessageBoxW


def safe(folder):
    """Only a folder that setup made: its own marker file, called EDITH, and not a folder someone unzipped or works in."""
    return (os.path.basename(folder) == "EDITH" and os.path.basename(os.path.dirname(folder)) == "Programs"
            and os.path.isfile(os.path.join(folder, "edith-install.json")) and os.path.isfile(os.path.join(folder, "main.py")))


def main():
    if not safe(HERE):
        SAY(None, "This copy of EDITH was not made by setup, so nothing was removed. You can delete the folder yourself.", "EDITH", 0x40)
        return 1
    k = ctypes.windll.kernel32
    h = k.OpenMutexW(0x100000, False, "Local\\VoiceNotchSingleInstance")
    if h:
        k.CloseHandle(h)
        SAY(None, "EDITH is open. Quit it first, then uninstall again.", "EDITH", 0x40)
        return 1
    if SAY(None, "Remove EDITH from this PC?\n\nIts chats and settings go too. Your notes in Documents stay.", "EDITH", 0x4 | 0x20 | 0x100) != 6:
        return 0
    import winreg
    script = "foreach($f in 'Programs','Startup'){$l=Join-Path ([Environment]::GetFolderPath($f)) 'EDITH.lnk';if(Test-Path $l){Remove-Item $l}}"
    subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script], creationflags=0x08000000, timeout=40)
    try:
        winreg.DeleteKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Uninstall\EDITH")
    except OSError:
        pass
    os.chdir(os.path.dirname(HERE))
    subprocess.Popen('cmd /c ping -n 4 127.0.0.1 >nul & rmdir /s /q "%s"' % HERE, creationflags=0x08000000)      # after this program has let go of the folder
    return 0


if __name__ == "__main__":
    sys.exit(main())
