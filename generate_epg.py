} kanalu.")
import csv
import gzip
import re
import unicodedata
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timezone

# Ověřené funkční zdroje pro CZ / SK / HU (2026)
EPG_URLS = [
    "https://epg.lat/files/cz.xml.gz",
    "https://epg.lat/files/sk.xml.gz",
    "https://epg.lat/files/hu.xml.gz",
    "https://epgshare01.online/epgshare01/epg_ripper_CZ1.xml.gz",
    "https://epgshare01.online/epgshare01/epg_ripper_SK1.xml.gz",
    "https://epgshare01.online/epgshare01/epg_ripper_HU1.xml.gz",
    "https://raw.githubusercontent.com/370network/skylink-xmltv/main/a3b_a1.xml.gz",
]

# Překladový slovník názvů, které se v XMLTV píšou jinak než ve vašem CSV
ALIASES = {
    "jednotka": ["jednotka", "rtvs1", "stvr1"],
    "dvojka": ["dvojka", "rtvs2", "stvr2"],
    "rtvs24": ["rtvs24", "stvr24", "24"],
    "rtvssport": ["rtvssport", "stvrsport", "sport"],
    "rtvso": ["rtvso", "stvro", "trojka"],
    "ct4sport": ["ctsport", "ct4sport"],
    "ctdart": ["ctdart", "ctd", "ctart", "ctdctart"],
    "markiza": ["markiza", "tvmarkiza"],
    "joj": ["joj", "tvjoj"],
    "dajto": ["dajto", "tvdajto"],
    "doma": ["doma", "tvdoma"],
    "lux": ["lux", "tvlux"],
    "barrandov": ["barrandov", "tvbarrandov"],
    "kinobarrandov": ["kinobarrandov", "barrandovkino"],
    "cnnprimanews": ["cnnprimanews", "primacnnnews"],
    "seznam": ["seznam", "seznamcz", "televizeseznam"],
    "slageroriginal": ["slageroriginal", "slagrtv"],
    "slagrmuzika": ["slagrmuzika", "slager2"],
    "retromusic": ["retromusic", "retromusictelevision"],
    "discovery": ["discovery", "discoverychannel"],
    "animalplanet": ["animalplanet"],
    "historychannel": ["historychannel", "history"],
    "h2": ["h2", "history2"],
    "nationalgeographic": ["nationalgeographic", "natgeo"],
    "nationalgeographicwild": ["nationalgeographicwild", "natgeowild"],
    "discoveryinvestigation": ["discoveryinvestigation", "id", "investigationdiscovery"],
    "automotorundsportchannel": ["automotorundsport", "automotorsport"],
    "thefishingandhunting": ["fishingandhunting", "thefishingandhunting"],
    "paprika": ["paprika", "tvpaprika"],
    "m4sport": ["m4sport", "m4"],
    "dunatv": ["dunatv", "duna"],
    "rtlklub": ["rtlklub", "rtl"],
    "rtl": ["rtlplus", "rtlharom"],
    "cartoonnetworkhu": ["cartoonnetwork"],
    "nickelodeonhu": ["nickelodeon"],
    "nickjunior": ["nickjr", "nickjunior"],
}

FAKE_WORDS = (
    "denni blok", "odpoledni blok", "vecerni blok", "nocni blok", "ranni blok",
    "denny blok", "poobedny blok", "vecerny blok", "nocny blok", "ranny blok",
    "no information", "no data", "no programme", "no program"
)

def norm(text: str) -> str:
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii")
    text = text.lower()
    text = re.sub(r"\b(hd|fhd|uhd|4k|sd|tv|sk|cz|hu)\b", "", text)
    return re.sub(r"[^a-z0-9]", "", text)

def expand_names(name: str) -> set[str]:
    base = norm(name)
    out = {base}
    if base in ALIASES:
        out.update(ALIASES[base])
    return out

def is_real_title(title: str) -> bool:
    clean = unicodedata.normalize("NFKD", title).encode("ascii", "ignore").decode("ascii").lower().strip()
    if not clean or clean in ("program", "programme", "vysilani", "vysielanie"):
        return False
    return not any(fw in clean for fw in FAKE_WORDS)

def parse_xmltv_time(ts: str) -> datetime | None:
    if not ts:
        return None
    m = re.match(r"^(\d{14})", ts.strip())
    if not m:
        return None
    return datetime.strptime(m.group(1), "%Y%m%d%H%M%S").replace(tzinfo=timezone.utc)

# 1. Načtení vašich kanálů z CSV
my_channels = []
with open("channels.csv", encoding="utf-8") as f:
    for row in csv.DictReader(f):
        cid = (row.get("channel_id") or "").strip()
        name = (row.get("name") or "").strip()
        if cid and name:
            my_channels.append((cid, name, expand_names(name)))

# Uložíme nejlepší kandidáty pro každý kanál: my_cid -> (pocet_poradu, source_url, channel_elem, list_of_progs)
best_for_channel = {}
successful_sources = 0

for url in EPG_URLS:
    print(f"Stahuji {url} ...")
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=120) as resp:
            raw = resp.read()
            if url.endswith(".gz") or raw[:2] == b"\x1f\x8b":
                raw = gzip.decompress(raw)
        root = ET.fromstring(raw)
        successful_sources += 1
        print(f"OK: {url} stazeno.")
    except Exception as e:
        print(f"VAROVANI: {url} selhalo ({e}), preskakuji...")
        continue

    # Posbíráme jen skutečné pořady (bez "Denní blok" apod.)
    progs_by_src = {}
    for prog in root.findall("programme"):
        src_id = prog.get("channel", "")
        title_el = prog.find("title")
        title_txt = title_el.text if (title_el is not None and title_el.text) else ""
        if is_real_title(title_txt):
            progs_by_src.setdefault(src_id, []).append(prog)

    # Najdeme shodu kanálů
    for ch in root.findall("channel"):
        src_id = ch.get("id", "")
        progs = progs_by_src.get(src_id)
        # Pokud má zdroj méně než 5 reálných pořadů, jde o prázdný/falešný kanál -> ignorujeme
        if not progs or len(progs) < 5:
            continue

        src_names = {norm(dn.text) for dn in ch.findall("display-name") if dn.text}
        src_names.add(norm(src_id))
        src_names.add(norm(src_id.split(".")[0]))

        for my_cid, my_name, my_aliases in my_channels:
            if src_id == my_cid or (my_aliases & src_names):
                prev = best_for_channel.get(my_cid)
                # Vybereme zdroj, který má pro tento kanál VÍCE reálných pořadů
                if prev is None or len(progs) > prev[0]:
                    best_for_channel[my_cid] = (len(progs), url, ch, progs)

if successful_sources == 0:
    raise RuntimeError("Nepodarilo se stahnout zadny EPG zdroj!")

# 2. Sestavení výsledného XMLTV
out_tv = ET.Element("tv", {"generator-info-name": "GitHub-EPG-Merger"})
now = datetime.now(timezone.utc)

print("\n=== VYSLEDEK PAROVANI (POUZE REALNE PORADY) ===")
for my_cid, my_name, _ in my_channels:
    entry = best_for_channel.get(my_cid)
    if not entry:
        print(f"[CHYBI] {my_name} ({my_cid})")
        continue

    count, src_url, src_ch, progs = entry
    new_ch = ET.SubElement(out_tv, "channel", {"id": my_cid})
    dn = ET.SubElement(new_ch, "display-name")
    dn.text = my_name
    icon = src_ch.find("icon")
    if icon is not None:
        ET.SubElement(new_ch, "icon", icon.attrib)

    max_stop = None
    for prog in progs:
        new_prog = ET.fromstring(ET.tostring(prog))
        new_prog.set("channel", my_cid)
        out_tv.append(new_prog)
        st = parse_xmltv_time(prog.get("stop", ""))
        if st and (max_stop is None or st > max_stop):
            max_stop = st

    days = round((max_stop - now).total_seconds() / 86400, 1) if max_stop else 0
    short_src = src_url.split("/")[-1]
    print(f"[OK] {my_name} -> {short_src} | {count} poradu ({days} dni)")

xml_bytes = ET.tostring(out_tv, encoding="utf-8", xml_declaration=True)
with gzip.open("epg.xml.gz", "wb") as f:
    f.write(xml_bytes)

print(f"\nHOTOVO: Celkem sparovano {len(best_for_channel)} z {len(my_channels)} kanalu.")
