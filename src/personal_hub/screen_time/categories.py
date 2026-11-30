"""Local usage categories. Defaults are suggestions; exact user rules take priority."""

from collections.abc import Mapping

from personal_hub.screen_time.contracts import AppRule

USAGE_CATEGORIES = (
    "Uncategorized",
    "Browsers",
    "Communication",
    "Development",
    "Education",
    "Entertainment",
    "Games",
    "News & reading",
    "Productivity",
    "Shopping",
    "Social",
    "Utilities",
)

_APPS = {
    "Browsers": (
        "chrome.exe",
        "msedge.exe",
        "brave.exe",
        "firefox.exe",
        "opera.exe",
        "vivaldi.exe",
    ),
    "Communication": (
        "discord.exe",
        "slack.exe",
        "teams.exe",
        "ms-teams.exe",
        "zoom.exe",
        "outlook.exe",
        "telegram.exe",
        "whatsapp.exe",
        "thunderbird.exe",
    ),
    "Development": (
        "code.exe",
        "devenv.exe",
        "pycharm64.exe",
        "idea64.exe",
        "webstorm64.exe",
        "cursor.exe",
        "gitkraken.exe",
        "githubdesktop.exe",
    ),
    "Entertainment": ("spotify.exe", "vlc.exe", "netflix.exe", "wmplayer.exe"),
    "Games": ("steam.exe", "epicgameslauncher.exe", "battle.net.exe", "riotclientservices.exe"),
    "Productivity": (
        "winword.exe",
        "excel.exe",
        "powerpnt.exe",
        "onenote.exe",
        "notion.exe",
        "obsidian.exe",
        "acrobat.exe",
        "acrord32.exe",
        "personalhub.exe",
    ),
    "Utilities": (
        "explorer.exe",
        "taskmgr.exe",
        "systemsettings.exe",
        "notepad.exe",
        "calc.exe",
        "calculatorapp.exe",
        "windowsterminal.exe",
        "powershell.exe",
        "pwsh.exe",
        "cmd.exe",
    ),
}
_SITES = {
    "Communication": (
        "mail.google.com",
        "outlook.live.com",
        "outlook.office.com",
        "teams.microsoft.com",
        "slack.com",
        "discord.com",
        "zoom.us",
        "web.whatsapp.com",
    ),
    "Development": (
        "github.com",
        "gitlab.com",
        "bitbucket.org",
        "stackoverflow.com",
        "developer.mozilla.org",
        "docs.python.org",
        "pypi.org",
        "npmjs.com",
    ),
    "Education": ("khanacademy.org", "coursera.org", "edx.org", "udemy.com", "wikipedia.org"),
    "Entertainment": (
        "youtube.com",
        "netflix.com",
        "twitch.tv",
        "spotify.com",
        "hulu.com",
        "disneyplus.com",
    ),
    "Games": ("steampowered.com", "epicgames.com", "gog.com"),
    "News & reading": (
        "bbc.com",
        "bbc.co.uk",
        "reuters.com",
        "apnews.com",
        "theguardian.com",
        "nytimes.com",
    ),
    "Productivity": (
        "docs.google.com",
        "drive.google.com",
        "calendar.google.com",
        "notion.so",
        "notion.com",
        "office.com",
        "microsoft365.com",
        "trello.com",
        "asana.com",
        "figma.com",
        "canva.com",
    ),
    "Shopping": ("amazon.com", "ebay.com", "etsy.com", "walmart.com", "target.com", "bestbuy.com"),
    "Social": (
        "reddit.com",
        "facebook.com",
        "instagram.com",
        "x.com",
        "twitter.com",
        "tiktok.com",
        "linkedin.com",
    ),
}
_APP_CATEGORIES = {app: category for category, apps in _APPS.items() for app in apps}
_SITE_CATEGORIES = {site: category for category, sites in _SITES.items() for site in sites}


def default_category(identity: str, *, website: bool = False) -> str:
    identity = identity.casefold()
    if not website:
        return _APP_CATEGORIES.get(identity, "Uncategorized")
    # Longest matching hostname wins, with a dot boundary to avoid lookalike domains.
    parts = identity.rstrip(".").split(".")
    for index in range(len(parts) - 1):
        if category := _SITE_CATEGORIES.get(".".join(parts[index:])):
            return category
    return "Uncategorized"


def usage_label(identity: str, rules: Mapping[str, AppRule], *, website: bool = False):
    rule = rules.get(identity.casefold(), AppRule())
    return rule.name or identity, (
        rule.category if rule.category is not None else default_category(identity, website=website)
    )
