import gzip
import json
import re
import unicodedata
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timezone

# 1. Váš přímý XMLTV odkaz z EPGRelay (vložte místo uvozovek)
EPGRELAY_URL = "https://epgrelay.com/e/4AoK8TxkBVxK7lGfE-bokw"

# 2. Doplňkové zdroje pro stanice, které mají v epg-relay-mappings.json nastaveno epg_id: null
BACKUP_URLS = [
    "https://epgshare01.online/epgshare01/epg_ripper_CZ1.xml.gz",
    "https://epgshare01.online/epgshare01/epg_ripper_SK1.xml.gz",
    "https://epgshare01.online/epgshare01/epg_ripper_HU1.xml.gz",
    "https://www.open-epg.com/files/czech1.xml.gz",
    "https://www.open-epg.com/files/czech2.xml.gz",
    "https://www.open-epg.com/files/slovakia1.xml.gz",
    "https://www.open-epg.com/files/hungary1.xml.gz",
    "https://epg.lat/files/cz.xml.gz",
    "https://epg.lat/files/sk.xml.gz",
    "https://epg.lat/files/hu.xml.gz",
]

ALIASES = {
    "jednotka": ["jednotka", "rtvs1", "stvr1"],
    "dvojka": ["dvojka", "rtvs2", "stvr2"],
    "rtvs24": ["rtvs24", "stvr24", "24"],
    "rtvssport": ["rtvssport", "stvrsport", "sport"],
    "ct4sport": ["ctsport", "ct4sport"],
    "ctdart": ["ctdart", "ctd", "ctart", "ctdctart"],
    "markiza": ["markiza", "tvmarkiza"],
    "joj": ["joj", "tvjoj"],
    "dajto": ["dajto", "tvdajto"],
    "doma": ["doma", "tvdoma"],
    "discovery": ["discovery", "discoverychannel"],
    "historychannel": ["historychannel", "history"],
    "h2": ["h2", "history2"],
    "nationalgeographic": ["nationalgeographic", "natgeo"],
    "nationalgeographicwild": ["nationalgeographicwild", "natgeowild"],
    "discoveryinvestigation": ["discoveryinvestigation", "id", "investigationdiscovery"],
}

FAKE_WORDS = (
    "blok", "no information", "no data", "no programme", "no program",
    "vysilani", "vysielanie", "program", "programme"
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
    if not clean or len(clean) < 2:
        return False
    return not any(fw in clean for fw in FAKE_WORDS)

def parse_xmltv_time(ts: str) -> datetime | None:
    if not ts:
        return None
    m = re.match(r"^(\d{14})", ts.strip())
    return datetime.strptime(m.group(1), "%Y%m%d%H%M%S").replace(tzinfo=timezone.utc) if m else None

def download_xml(url: str) -> ET.Element:
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=120) as resp:
        raw = resp.read()
        if url.endswith(".gz") or raw[:2] == b"\x1f\x8b":
            raw = gzip.decompress(raw)
    return ET.fromstring(raw)

with open("epg-relay-mappings.json", encoding="utf-8") as f:
    cfg = json.load(f)

channels_cfg = [c for c in cfg.get("channels", []) if (c.get("tvg_id") or "").strip()]
best_for_channel = {}  # tvg_id -> (max_stop_ts, count, source_label, ch_elem, progs)

# 1. Načtení dat z EPGRelay (pokud je vyplněna URL)
if EPGRELAY_URL.strip():
    print("Stahuji EPGRelay...")
    try:
        root = download_xml(EPGRELAY_URL.strip())
        progs_by_id = {}
        max_by_id = {}
        for prog in root.findall("programme"):
            cid = prog.get("channel", "")
            progs_by_id.setdefault(cid, []).append(prog)
            st = parse_xmltv_time(prog.get("stop", ""))
            if st and st.timestamp() > max_by_id.get(cid, 0):
                max_by_id[cid] = st.timestamp()

        ch_elems = {ch.get("id", ""): ch for ch in root.findall("channel")}
        for item in channels_cfg:
            tid = item["tvg_id"].strip()
            eid = (item.get("epg_id") or "").strip()
            lookup = tid if tid in progs_by_id else eid
            if lookup and lookup in progs_by_id and len(progs_by_id[lookup]) > 0:
                ch_el = ch_elems.get(lookup) or ET.Element("channel", {"id": tid})
                best_for_channel[tid] = (max_by_id.get(lookup, 0), len(progs_by_id[lookup]), "EPGRelay", ch_el, progs_by_id[lookup])
    except Exception as e:
        print(f"VAROVANI: EPGRelay selhal ({e})")

# 2. Doplnění chybějících stanic (kde epg_id == null) nebo krátkých rozsahů z backup zdrojů
for url in BACKUP_URLS:
    print(f"Stahuji doplnkovy zdroj {url} ...")
    try:
        root = download_xml(url)
    except Exception as e:
        print(f"VAROVANI: {url} selhalo ({e}), preskakuji...")
        continue

    progs_by_src = {}
    max_by_src = {}
    for prog in root.findall("programme"):
        src_id = prog.get("channel", "")
        title_el = prog.find("title")
        title_txt = title_el.text if (title_el is not None and title_el.text) else ""
        if is_real_title(title_txt):
            progs_by_src.setdefault(src_id, []).append(prog)
            st = parse_xmltv_time(prog.get("stop", ""))
            if st and st.timestamp() > max_by_src.get(src_id, 0):
                max_by_src[src_id] = st.timestamp()

    for ch in root.findall("channel"):
        src_id = ch.get("id", "")
        progs = progs_by_src.get(src_id)
        if not progs or len(progs) < 20:
            continue

        src_names = {norm(dn.text) for dn in ch.findall("display-name") if dn.text}
        src_names.add(norm(src_id))
        src_names.add(norm(src_id.split(".")[0]))
        src_max = max_by_src.get(src_id, 0)

        for item in channels_cfg:
            tid = item["tvg_id"].strip()
            aliases = expand_names(item["name"])
            if src_id == tid or (aliases & src_names):
                prev = best_for_channel.get(tid)
                # Doplníme pokud chybí, nebo pokud má doplňkový zdroj o >24h delší program než EPGRelay
                if prev is None or (src_max > prev[0] + 86400):
                    best_for_channel[tid] = (src_max, len(progs), url.split("/")[-1], ch, progs)

out_tv = ET.Element("tv", {"generator-info-name": "GitHub-EPG-Merger"})
now_ts = datetime.now(timezone.utc).timestamp()

for item in channels_cfg:
    tid = item["tvg_id"].strip()
    name = item["name"].strip()
    entry = best_for_channel.get(tid)
    if not entry:
        print(f"[CHYBI] {name} ({tid})")
        continue
    max_ts, count, src_lbl, src_ch, progs = entry
    new_ch = ET.SubElement(out_tv, "channel", {"id": tid})
    dn = ET.SubElement(new_ch, "display-name")
    dn.text = name
    icon = src_ch.find("icon")
    if icon is not None:
        ET.SubElement(new_ch, "icon", icon.attrib)
    for prog in progs:
        new_prog = ET.fromstring(ET.tostring(prog))
        new_prog.set("channel", tid)
        out_tv.append(new_prog)
    days = round((max_ts - now_ts) / 86400, 1) if max_ts else 0
    print(f"[OK] {name} -> {src_lbl} | {count} poradu ({days} dni)")

with gzip.open("epg.xml.gz", "wb") as f:
    f.write(ET.tostring(out_tv, encoding="utf-8", xml_declaration=True))

print(f"\nHOTOVO: Sparovano {len(best_for_channel)} z {len(channels_cfg)} kanalu.")
