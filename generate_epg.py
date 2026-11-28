import csv
import urllib.request
import xml.etree.ElementTree as ET
import gzip

URLS = [
    "https://epg.pw/xmltv/epg_CZ.xml.gz",
    "https://epg.pw/xmltv/epg_SK.xml.gz",
    "https://epg.pw/xmltv/epg_HU.xml.gz"
]

channels_map = {}
with open("kanaly_komplet.csv", encoding="utf-8") as f:
    reader = csv.DictReader(f)
    for row in reader:
        tid = (row.get("tvg_id") or "").strip()
        dname = (row.get("display_name") or row.get("tvg_name") or tid).strip()
        if tid:
            channels_map[tid] = dname

out_tv = ET.Element("tv")

for cid, dname in channels_map.items():
    new_ch = ET.SubElement(out_tv, "channel", id=cid)
    new_dn = ET.SubElement(new_ch, "display-name", lang="cs")
    new_dn.text = dname

for url in URLS:
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=90) as resp:
        xml_bytes = gzip.decompress(resp.read())
    root = ET.fromstring(xml_bytes)

    for prog in root.findall("programme"):
        cid = prog.get("channel")
        if cid in channels_map:
            new_prog = ET.SubElement(
                out_tv,
                "programme",
                start=prog.get("start"),
                stop=prog.get("stop"),
                channel=cid
            )
            title = prog.find("title")
            if title is not None and title.text:
                t = ET.SubElement(new_prog, "title", lang="cs")
                t.text = title.text
            desc = prog.find("desc")
            if desc is not None and desc.text:
                d = ET.SubElement(new_prog, "desc", lang="cs")
                d.text = desc.text

tree = ET.ElementTree(out_tv)
ET.indent(tree, space="  ")
with open("epg.xml", "wb") as f:
    f.write(b'<?xml version="1.0" encoding="UTF-8"?>\n')
    tree.write(f, encoding="utf-8", xml_declaration=False)
