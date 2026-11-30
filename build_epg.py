import csv
import gzip
import re
import unicodedata
import urllib.request
import xml.etree.ElementTree as ET

# Veřejné 7-14denní EPG zdroje (CZ, SK, HU)
EPG_URLS = [
    "https://epg.ovh/cz.gz",
    "https://epg.ovh/sk.gz",
    "https://epg.ovh/hu.gz",
]

def norm(text: str) -> str:
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii")
    text = text.lower()
    text = re.sub(r"\b(hd|fhd|uhd|4k|sd|tv|sk|cz|hu)\b", "", text)
    return re.sub(r"[^a-z0-9]", "", text)

# 1. Načtení vašich kanálů z channels.csv
my_channels = []
with open("channels.csv", encoding="utf-8") as f:
    for row in csv.DictReader(f):
        cid = (row.get("channel_id") or "").strip()
        name = (row.get("name") or "").strip()
        if cid and name:
            my_channels.append((cid, name, norm(name)))

# 2. Stažení a sloučení EPG zdrojů
out_tv = ET.Element("tv", {"generator-info-name": "GitHub-EPG-Merger"})
matched_ids = {}  # source_xml_id -> list of my_channel_ids
added_channels = set()

for url in EPG_URLS:
    print(f"Stahuji {url} ...")
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=60) as resp:
        raw = resp.read()
        if url.endswith(".gz") or raw[:2] == b"\x1f\x8b":
            raw = gzip.decompress(raw)

    root = ET.fromstring(raw)

    # Mapování kanálů podle display-name nebo ID
    for ch in root.findall("channel"):
        src_id = ch.get("id", "")
        names = [norm(dn.text) for dn in ch.findall("display-name") if dn.text]
        names.append(norm(src_id))

        for my_cid, my_name, my_norm in my_channels:
            if src_id == my_cid or (my_norm and my_norm in names):
                matched_ids.setdefault(src_id, set()).add(my_cid)
                if my_cid not in added_channels:
                    new_ch = ET.SubElement(out_tv, "channel", {"id": my_cid})
                    dn = ET.SubElement(new_ch, "display-name")
                    dn.text = my_name
                    icon = ch.find("icon")
                    if icon is not None:
                        ET.SubElement(new_ch, "icon", icon.attrib)
                    added_channels.add(my_cid)

    # Kopírování pořadů pro spárované kanály
    for prog in root.findall("programme"):
        src_id = prog.get("channel", "")
        if src_id in matched_ids:
            for my_cid in matched_ids[src_id]:
                new_prog = ET.fromstring(ET.tostring(prog))
                new_prog.set("channel", my_cid)
                out_tv.append(new_prog)

# 3. Uložení výsledného komprimovaného XMLTV souboru
xml_bytes = ET.tostring(out_tv, encoding="utf-8", xml_declaration=True)
with gzip.open("epg.xml.gz", "wb") as f:
    f.write(xml_bytes)

print(f"Hotovo: spárováno {len(added_channels)} z {len(my_channels)} kanálů.")
