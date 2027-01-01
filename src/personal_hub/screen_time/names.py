"""Readable names for recorded identities. Display only: storage and sync keep the identity."""

_APPS = {
    "acrobat.exe": "Adobe Acrobat",
    "acrord32.exe": "Adobe Reader",
    "applicationframehost.exe": "Windows app",
    "battle.net.exe": "Battle.net",
    "brave.exe": "Brave",
    "calculatorapp.exe": "Calculator",
    "chrome.exe": "Google Chrome",
    "cmd.exe": "Command Prompt",
    "code.exe": "Visual Studio Code",
    "devenv.exe": "Visual Studio",
    "epicgameslauncher.exe": "Epic Games",
    "excel.exe": "Excel",
    "explorer.exe": "File Explorer",
    "githubdesktop.exe": "GitHub Desktop",
    "gitkraken.exe": "GitKraken",
    "idea64.exe": "IntelliJ IDEA",
    "ms-teams.exe": "Microsoft Teams",
    "msedge.exe": "Microsoft Edge",
    "notepad++.exe": "Notepad++",
    "obs64.exe": "OBS Studio",
    "onenote.exe": "OneNote",
    "personalhub.exe": "Personal Hub",
    "powerpnt.exe": "PowerPoint",
    "powershell.exe": "PowerShell",
    "pwsh.exe": "PowerShell",
    "pycharm64.exe": "PyCharm",
    "snippingtool.exe": "Snipping Tool",
    "steamwebhelper.exe": "Steam",
    "systemsettings.exe": "Windows Settings",
    "taskmgr.exe": "Task Manager",
    "teams.exe": "Microsoft Teams",
    "vlc.exe": "VLC",
    "webstorm64.exe": "WebStorm",
    "whatsapp.exe": "WhatsApp",
    "windowsterminal.exe": "Windows Terminal",
    "winword.exe": "Word",
    "wmplayer.exe": "Windows Media Player",
    # Media sessions can report an application ID instead of an executable.
    "308046b0af4a39cb": "Firefox",
    "microsoft.zunemusic_8wekyb3d8bbwe!microsoft.zunemusic": "Media Player",
}


def friendly_name(identity: str, *, website: bool = False) -> str:
    """Return a readable name, or the identity itself when nothing better is known."""

    key = identity.casefold()
    if website:
        return identity[4:] if key.startswith("www.") and key.count(".") > 1 else identity
    if known := _APPS.get(key):
        return known
    if "!" in identity:
        # Packaged Windows apps: "Publisher.Name_hash!Entry".
        package, _, entry = identity.partition("!")
        name = entry if entry and entry.casefold() != "app" else package.partition("_")[0]
        return name.rpartition(".")[2] or identity
    if key.endswith(".exe") and len(identity) > 4:
        stem = identity[:-4]
        return stem[0].upper() + stem[1:]
    return identity
