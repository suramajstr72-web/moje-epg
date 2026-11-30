import csv
import gzip
import re
import unicodedata
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timezone

# Zdroje s reálným TV programem (EPGShare01 má plné popisky pořadů pro CZ/SK/HU)
EPG_URLS = [
    "https://epgshare01.online/epgshare01/epg_ripper_CZ1.xml.gz",
    "https://epgshare01.online/epgshare01/epg_ripper_SK1.xml.gz",
    "https://epgshare01.online/epgshare01/epg_ripper_HU1.xml.gz",
    "https://epgshare01.online/epgshare01/epg_ripper_ALL_SOURCES1.xml.gz",
]

# Zástupné názvy, které skript automaticky zahodí jako neplatné
FAKE_TITLES = {
    "denni blok", "odpoledni blok", "vecerni blok", "nocni blok", "ranni blok",
    "denny blok", "poobedny blok", "vecerny blok", "nocny blok", "ranny blok",
    "program", "programme", "no information", "no data", "vysilani", "vysielanie"
}

def norm(text: str) -> str:
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii")
    text = text.lower()
    text = re.sub(r"\b(hd|fhd|uhd|4k|sd|tv|sk|cz|hu)\b", "", text)
    return re.sub(r"[^a-z0-9]", "", text)

def is_fake_title(title: str) -> bool:
    clean = unicodedata.normalize("NFKD", title).encode("ascii", "ignore").decode("ascii").lower().strip()
    return clean in FAKE_TITLES

def parse_xmltv_time(ts: str) -> datetime | None:
    if not ts:
        return None
    m = re.match(r"^(\d{14})", ts.strip())
    if not m:
        return None
    return datetime.strptime(m.group(1), "%Y%m%d%H%M%S").replace(tzinfo=timezone.utc)

my_channels = []
with open("channels.csv", encoding="utf-8") as f:
    for row in csv.DictReader(f):
        cid = (row.get("channel_id") or "").strip()
        name = (row.get("name") or "").strip()
        if cid and name:
            my_channels.append((cid, name, norm(name)))

out_tv = ET.Element("tv", {"generator-info-name": "GitHub-EPG-Merger"})
added_channels = {}
max_stop_time = {}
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
    except Exception as e:
        print(f"VAROVANI: Zdroj {url} selhal ({e}), preskakuji...")
        continue

    # Nejprve posbíráme pořady podle src_id a vyfiltrujeme "Denní blok" apod.
    progs_by_src = {}
    for prog in root.findall("programme"):
        src_id = prog.get("channel", "")
        title_el = prog.find("title")
        title_txt = title_el.text if (title_el is not None and title_el.text) else ""
        if not title_txt or is_fake_title(title_txt):
            continue
        progs_by_src.setdefault(src_id, []).append(prog)

    matched_ids = {}
    for ch in root.findall("channel"):
        src_id = ch.get("id", "")
        # Pokud zdroj nemá pro tento kanál žádné reálné pořady, přeskočíme ho
        if src_id not in progs_by_src:
            continue

        names = [norm(dn.text) for dn in ch.findall("display-name") if dn.text]
        names.append(norm(src_id))

        for my_cid, my_name, my_norm in my_channels:
            if my_cid in added_channels:
                continue
            if src_id == my_cid or (my_norm and my_norm in names):
                matched_ids.setdefault(src_id, set()).add(my_cid)
                new_ch = ET.SubElement(out_tv, "channel", {"id": my_cid})
                dn = ET.SubElement(new_ch, "display-name")
                dn.text = my_name
                icon = ch.find("icon")
                if icon is not None:
                    ET.SubElement(new_ch, "icon", icon.attrib)
                added_channels[my_cid] = url

    for src_id, my_cids in matched_ids.items():
        for prog in progs_by_src[src_id]:
            stop_dt = parse_xmltv_time(prog.get("stop", ""))
            for my_cid in my_cids:
                new_prog = ET.fromstring(ET.tostring(prog))
                new_prog.set("channel", my_cid)
                out_tv.append(new_prog)
                if stop_dt and (my_cid not in max_stop_time or stop_dt > max_stop_time[my_cid]):
                    max_stop_time[my_cid] = stop_dt

if successful_sources == 0:
    raise RuntimeError("Nepodarilo se stahnout zadny EPG zdroj!")

xml_bytes = ET.tostring(out_tv, encoding="utf-8", xml_declaration=True)
with gzip.open("epg.xml.gz", "wb") as f:
    f.write(xml_bytes)

now = datetime.now(timezone.utc)
print("\n=== PREHLED SPAROVANI A DELKY EPG ===")
for my_cid, my_name, _ in my_channels:
    src = added_channels.get(my_cid)
    if not src:
        print(f"[CHYBI] {my_name} ({my_cid})")
    else:
        days = round((max_stop_time[my_cid] - now).total_seconds() / 86400, 1) if my_cid in max_stop_time else 0
        short_src = src.split("/")[-1]
        print(f"[OK] {my_name} -> {short_src} ({days} dni)")

print(f"\nCelkem sparovano: {len(added_channels)} z {len(my_channels)} kanalu.")
