import re
from urllib.error import URLError
from urllib.request import Request, urlopen

USER_AGENT = "caliperforge-neo-watch/0.1 (+https://github.com/caliperforge/neo-watch)"
PREVIOUS = "https://www.minorplanetcenter.net/iau/NEO/ToConfirm_PrevDes.html"
MPECS = "https://www.minorplanetcenter.net/mpec/RecentMPECs.html"
OBSERVATIONS = "https://cgi.minorplanetcenter.net/cgi-bin/showobsorbs.cgi?Obj={}&obs=y"


def _get(url: str) -> str:
    with urlopen(Request(url, headers={"User-Agent": USER_AGENT}), timeout=30) as response:
        if response.status != 200:
            raise RuntimeError(f"{url} answered {response.status}")
        return response.read().decode()


def previous() -> dict[str, tuple[str | None, str | None]]:
    body = _get(PREVIOUS)
    fates: dict[str, tuple[str | None, str | None]] = {
        temp: (None, fate) for temp, fate in re.findall(r"<li> (\S+) ((?:was|does) .+?) \(", body)
    }
    fates |= {
        temp: (re.sub(r"</?sub>", "", desig), None) for desig, temp in re.findall(r"<li>\s*(.+?) = (\S+) \(", body)
    }
    return fates


def circulars() -> dict[str, str]:
    entries = re.findall(r'<li><a href="([^"]+)"><i>MPEC</i>.*\n\s*<ul>\n\s*<li>(.+)', _get(MPECS))
    return {title: "https://www.minorplanetcenter.net" + href for href, title in entries}


def stations(id: str) -> list[str] | None:
    try:
        (block,) = re.findall(r"<pre>(.*?)</pre>", _get(OBSERVATIONS.format(id)), re.DOTALL)
    except (URLError, TimeoutError, RuntimeError, ValueError):
        return None
    return sorted({line[77:80] for line in block.splitlines() if line.strip()})
