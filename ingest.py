"""Pipeline de Ingestão Offline (Fase 1) — Assistente de Manutenção RC1-50P-16001.

Constrói `data/maintenance.db` (SQLite + FTS5) a partir de:
1. EPLAN Mestre (`14-01E422737.pdf`, 1.312 págs, rev. 2022):
   - Páginas + texto vetorial completo + classificação de domínio/tipo
   - 29k+ bookmarks (`Seitenliste` + `Betriebsmittelbaum`) -> índice determinístico de dispositivos
   - 172k+ hyperlinks `/Subtype /Link` com parse de `highlight(page, [x0,y0,x1,y1])` -> grafo com coordenadas
   - Parsing tabular de I/O CLP (`=UESI`), planos de bornes (`KLEMMENPLAN`) e listas de peças (BOM)
2. Lista de Alarmes do Robô Yaskawa (`DX200_Alarm_List.pdf`, 625 págs):
   - Extração determinística por regex (código, subcódigo, título, descrição, solução, página) + FTS5
3. Glossário / Tabela De-Para Industrial (PT <-> DE <-> EN <-> EPLAN <-> Manual OEM) + FTS5.
"""

from __future__ import annotations

import re
import sqlite3
import time
from collections import Counter, defaultdict
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import pymupdf

from src.config import (
    CROPS_DIR,
    DATA_DIR,
    DB_PATH,
    DX200_ALARM_PDF,
    EPLAN_MASTER_PDF,
)
from src.eplan_cropper import render_eplan_crop
from src.glossary import GLOSSARY_ENTRIES


# Regexes compilados
RE_ACTION_REF = re.compile(r"/A\s+(\d+)\s+0\s+R")
RE_NEXT_REF = re.compile(r"/Next\s+(\d+)\s+0\s+R")
RE_HIGHLIGHT_JS = re.compile(
    r"highlight\s*\\?\(\s*(\d+)\s*,\s*\[\s*([-\d.]+)\s*,\s*([-\d.]+)\s*,\s*([-\d.]+)\s*,\s*([-\d.]+)\s*\]"
)
RE_IO_ADDR = re.compile(r"^(?:[EAQI]|PEW|PAW|EW|AW)\d+\.\d+$")
RE_EPLAN_REF = re.compile(r"^(?:=[A-Za-z0-9_+.-]+|\+)?/\d+[A-Za-z0-9_.-]*$")
RE_DX_HEADER = re.compile(
    r"^(\d{4})(?:\s*\[([^\]]+)\])?\s*[—–-]\s*(.+)$"
)
RE_DX_CATEGORY = re.compile(r"^(\dxxx alarms\s*[—–-].+)$")


def init_db(db_path: Path) -> sqlite3.Connection:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    if db_path.exists():
        db_path.unlink()

    conn = sqlite3.connect(str(db_path))
    conn.execute("PRAGMA journal_mode = WAL;")
    conn.execute("PRAGMA synchronous = OFF;")
    conn.execute("PRAGMA temp_store = MEMORY;")

    conn.executescript(
        """
        CREATE TABLE metadata (
            key TEXT PRIMARY KEY,
            value TEXT
        );

        -- 1. Páginas do EPLAN Mestre
        CREATE TABLE eplan_pages (
            pdf_page INTEGER PRIMARY KEY,
            eplan_page_id TEXT,
            func_group TEXT,
            title TEXT,
            page_type TEXT,
            domain TEXT,
            width REAL,
            height REAL,
            full_text TEXT
        );
        CREATE INDEX idx_eplan_pages_id ON eplan_pages(eplan_page_id);
        CREATE INDEX idx_eplan_pages_group ON eplan_pages(func_group);
        CREATE INDEX idx_eplan_pages_type ON eplan_pages(page_type);

        CREATE VIRTUAL TABLE eplan_pages_fts USING fts5(
            eplan_page_id,
            func_group,
            title,
            full_text,
            content='eplan_pages',
            content_rowid='pdf_page',
            tokenize='unicode61 remove_diacritics 2'
        );

        -- 2. Dispositivos (Betriebsmittelbaum)
        CREATE TABLE eplan_devices (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            full_tag TEXT,
            func_group TEXT,
            location TEXT,
            bmk TEXT,
            rep_type TEXT,
            eplan_ref TEXT,
            pdf_page INTEGER
        );
        CREATE INDEX idx_devices_full_tag ON eplan_devices(full_tag);
        CREATE INDEX idx_devices_bmk ON eplan_devices(bmk);
        CREATE INDEX idx_devices_page ON eplan_devices(pdf_page);
        CREATE INDEX idx_devices_group ON eplan_devices(func_group);

        CREATE VIRTUAL TABLE eplan_devices_fts USING fts5(
            full_tag,
            bmk,
            func_group,
            eplan_ref,
            content='eplan_devices',
            content_rowid='id',
            tokenize='unicode61 remove_diacritics 2'
        );

        -- 3. Grafo de Referências Cruzadas (/Subtype /Link + highlight bbox)
        CREATE TABLE eplan_links (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            src_page INTEGER,
            src_x0 REAL,
            src_y0 REAL,
            src_x1 REAL,
            src_y1 REAL,
            src_label TEXT,
            dst_page INTEGER,
            dst_x0 REAL,
            dst_y0 REAL,
            dst_x1 REAL,
            dst_y1 REAL,
            is_cross_page INTEGER
        );
        CREATE INDEX idx_links_src ON eplan_links(src_page, is_cross_page);
        CREATE INDEX idx_links_dst ON eplan_links(dst_page, is_cross_page);
        CREATE INDEX idx_links_label ON eplan_links(src_label);

        -- 4. Tabela de E/S do CLP (=UESI)
        CREATE TABLE eplan_plc_io (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            pdf_page INTEGER,
            eplan_page_id TEXT,
            cabinet TEXT,
            module_part TEXT,
            io_address TEXT,
            eplan_ref TEXT,
            device_pin TEXT,
            description_de TEXT
        );
        CREATE INDEX idx_io_addr ON eplan_plc_io(io_address);
        CREATE INDEX idx_io_pin ON eplan_plc_io(device_pin);
        CREATE INDEX idx_io_ref ON eplan_plc_io(eplan_ref);

        CREATE VIRTUAL TABLE eplan_plc_io_fts USING fts5(
            io_address,
            device_pin,
            eplan_ref,
            description_de,
            module_part,
            cabinet,
            content='eplan_plc_io',
            content_rowid='id',
            tokenize='unicode61 remove_diacritics 2'
        );

        -- 5. Planos de Bornes (KLEMMENPLAN)
        CREATE TABLE eplan_terminals (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            pdf_page INTEGER,
            eplan_page_id TEXT,
            terminal_strip TEXT,
            terminal_no TEXT,
            target_left TEXT,
            target_right TEXT,
            cable_name TEXT,
            cable_type TEXT,
            eplan_ref TEXT,
            function_text_de TEXT
        );
        CREATE INDEX idx_term_strip ON eplan_terminals(terminal_strip);
        CREATE INDEX idx_term_left ON eplan_terminals(target_left);
        CREATE INDEX idx_term_right ON eplan_terminals(target_right);

        CREATE VIRTUAL TABLE eplan_terminals_fts USING fts5(
            terminal_strip,
            terminal_no,
            target_left,
            target_right,
            cable_name,
            eplan_ref,
            function_text_de,
            content='eplan_terminals',
            content_rowid='id',
            tokenize='unicode61 remove_diacritics 2'
        );

        -- 6. Lista de Peças / BOM (STUECKLISTE / ARTIKELSTUECKLISTE)
        CREATE TABLE eplan_bom (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            pdf_page INTEGER,
            eplan_page_id TEXT,
            bom_type TEXT,
            bmk TEXT,
            part_number TEXT,
            manufacturer TEXT,
            designation TEXT,
            function_text_de TEXT,
            eplan_ref TEXT,
            qty TEXT
        );
        CREATE INDEX idx_bom_bmk ON eplan_bom(bmk);
        CREATE INDEX idx_bom_part ON eplan_bom(part_number);
        CREATE INDEX idx_bom_mfg ON eplan_bom(manufacturer);

        CREATE VIRTUAL TABLE eplan_bom_fts USING fts5(
            bmk,
            part_number,
            manufacturer,
            designation,
            function_text_de,
            eplan_ref,
            content='eplan_bom',
            content_rowid='id',
            tokenize='unicode61 remove_diacritics 2'
        );

        -- 7. Alarmes Yaskawa DX200 (Determinístico)
        CREATE TABLE dx200_alarms (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            code TEXT NOT NULL,
            subcode TEXT,
            category TEXT,
            title TEXT,
            description TEXT,
            remedy TEXT,
            source_doc TEXT,
            pdf_page INTEGER
        );
        CREATE INDEX idx_dx200_code ON dx200_alarms(code, subcode);

        CREATE VIRTUAL TABLE dx200_alarms_fts USING fts5(
            code,
            subcode,
            title,
            description,
            remedy,
            category,
            content='dx200_alarms',
            content_rowid='id',
            tokenize='unicode61 remove_diacritics 2'
        );

        -- 8. Glossário / Tabela De-Para (PT <-> DE <-> EN <-> EPLAN <-> Manual OEM)
        CREATE TABLE glossary (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            categoria TEXT,
            termo_pt TEXT,
            sinonimos_pt TEXT,
            termos_de TEXT,
            termos_en TEXT,
            prefixos_eplan TEXT,
            manual_oem TEXT,
            notas_pt TEXT
        );

        CREATE VIRTUAL TABLE glossary_fts USING fts5(
            termo_pt,
            sinonimos_pt,
            termos_de,
            termos_en,
            prefixos_eplan,
            manual_oem,
            notas_pt,
            content='glossary',
            content_rowid='id',
            tokenize='unicode61 remove_diacritics 2'
        );
        """
    )
    return conn


def classify_eplan_page(func_group: str, title: str) -> Tuple[str, str]:
    """Classifica (page_type, domain) com base no grupo funcional e título da folha."""
    fg = (func_group or "").upper()
    tl = (title or "").upper()

    if "STUECKLISTE" in tl or "STUELI" in tl or fg.startswith("=ART"):
        return "bom", "bom"
    if "KLEMMENPLAN" in tl:
        return "terminal_plan", "electrical"
    if "INHALTSVERZEICHNIS" in tl or fg == "=INH":
        return "toc", "general"
    if fg == "=UESI" or "PROFINET" in tl or "DIGITALEING" in tl or "DIGITALAUSG" in tl:
        return "plc_io", "plc"
    if fg == "=PN" or "+PN" in fg or "VENTILINSEL" in tl or "DRUCKLUFT" in tl or "EINZELVENTIL" in tl:
        return "pneumatic", "pneumatic"
    if fg == "=RO" or "ROBOTER" in tl:
        return "robot", "robot"
    if fg == "=ALG" or "DECKBLATT" in tl:
        return "overview", "general"
    return "electrical", "electrical"


def parse_eplan_toc(toc: List) -> Tuple[Dict[int, Tuple[str, str, str]], List[Tuple]]:
    """Extrai metadados das páginas (Seitenliste) e árvore de dispositivos (Betriebsmittelbaum)."""
    pages_meta: Dict[int, Tuple[str, str, str]] = {}
    devices: List[Tuple] = []

    idx_seitenliste = None
    idx_bmbaum = None
    idx_bmliste = None

    for i, item in enumerate(toc):
        lvl, title, _pno, _dest = item
        if lvl == 1:
            if title == "Seitenliste":
                idx_seitenliste = i
            elif title == "Betriebsmittelbaum":
                idx_bmbaum = i
            elif title == "Betriebsmittelliste":
                idx_bmliste = i

    # 1) Seitenliste: cada folha tem título no formato "=SS5/180 MODUL BESCHRIFTER OBEN" ou "/1 DECKBLATT"
    if idx_seitenliste is not None:
        end_sl = idx_bmbaum if idx_bmbaum is not None else len(toc)
        for lvl, title, pno, _dest in toc[idx_seitenliste + 1 : end_sl]:
            if lvl != 2 or pno <= 0:
                continue
            parts = title.strip().split(None, 1)
            page_id = parts[0] if parts else f"/{pno}"
            desc = parts[1].strip() if len(parts) > 1 else ""
            if page_id.startswith("="):
                func_group = page_id.split("/", 1)[0]
            else:
                func_group = "=ROOT"
            if pno not in pages_meta:
                pages_meta[pno] = (page_id, func_group, desc)

    # 2) Betriebsmittelbaum: hierarquia L2(=group) -> L3(+loc ou letra) -> L4(-BMK) -> L5(tipo) -> L6(=ref)
    if idx_bmbaum is not None:
        end_bm = idx_bmliste if idx_bmliste is not None else len(toc)
        stack: Dict[int, str] = {}
        rep_keywords = {
            "Allpolig",
            "Einpolig",
            "Übersicht",
            "Uebersicht",
            "Schaltschrankaufbau",
            "Fluid",
            "Klemmenplan",
            "Kabelplan",
            "SPS-Übersicht",
            "Paarquerverweis",
            "Grafik",
            "Extern",
            "Funktional",
        }
        for lvl, title, pno, _dest in toc[idx_bmbaum + 1 : end_bm]:
            t = title.strip()
            stack[lvl] = t
            # Limpa níveis mais profundos
            for k in list(stack.keys()):
                if k > lvl:
                    del stack[k]

            # Folha de ocorrência sempre contém uma referência de página (=GROUP/PAGE.COL ou /PAGE.COL)
            m_ref = re.search(r"(=[A-Za-z0-9_+.-]+/\S+|/\d+\S*)$", t)
            if not m_ref or pno <= 0:
                continue

            eplan_ref = m_ref.group(1)
            # Reconstrói func_group, location, bmk e rep_type a partir da pilha ancestral
            func_group = ""
            location = ""
            bmk_parts: List[str] = []
            rep_type = ""

            for k in sorted(stack.keys()):
                if k >= lvl or k < 2:
                    continue
                val = stack[k]
                if val in ("Ohne Strukturkennzeichen", "Ohne BMK"):
                    continue
                if val in rep_keywords:
                    rep_type = val
                elif val.startswith("="):
                    func_group = val
                elif val.startswith("+"):
                    location = val
                elif val.startswith("-") or re.match(r"^[A-Z0-9_.:+-]+$", val):
                    # Ignora nós agrupadores de letra única ('A', 'B', 'K', 'X', 'F', 'Q', 'Y'...)
                    if len(val) == 1 and val.isalpha() and k == 3:
                        continue
                    bmk_parts.append(val)

            if not bmk_parts:
                continue

            # Monta BMK e full_tag normalizado (ex.: =SS5-180BE0R ou =RO+RO12-10A0)
            bmk = bmk_parts[0]
            if len(bmk_parts) > 1 and bmk_parts[1].startswith("-"):
                bmk = bmk + ":" + bmk_parts[1].lstrip("-")
            if not bmk.startswith("-"):
                bmk = "-" + bmk

            prefix = f"{func_group}{location}" if (func_group or location) else eplan_ref.split("/")[0]
            full_tag = f"{prefix}{bmk}"

            devices.append((full_tag, func_group or eplan_ref.split("/")[0], location, bmk, rep_type, eplan_ref, pno))

    return pages_meta, devices


def match_words_in_rect(words: List[Tuple], rect: pymupdf.Rect, pad: float = 4.0) -> str:
    """Retorna o texto vetorial contido (ou imediatamente sobreposto) ao retângulo de um link."""
    rx0, ry0, rx1, ry1 = rect.x0 - pad, rect.y0 - pad, rect.x1 + pad, rect.y1 + pad
    hits = []
    for wx0, wy0, wx1, wy1, text, *_ in words:
        if wx1 >= rx0 and wx0 <= rx1 and wy1 >= ry0 and wy0 <= ry1:
            hits.append((wy0, wx0, text))
    if not hits:
        return ""
    hits.sort()
    return " ".join(h[2] for h in hits)[:120]


def parse_uesi_io_rows(page: pymupdf.Page, pdf_page: int, eplan_page_id: str) -> List[Tuple]:
    """Extrai linhas de E/S do CLP (Endereço, Ref EPLAN, Pino/Dispositivo, Descrição) de páginas =UESI."""
    lines = [ln.strip() for ln in page.get_text("text").splitlines() if ln.strip()]
    rows: List[Tuple] = []

    # Detecta código de módulo Siemens/ET200 na página (ex.: 6ES7 323-1BL00-0AA0)
    module_part = ""
    for ln in lines:
        if re.search(r"\b6ES7\b|\b6EP\b|\b6BK\b|\bET\s*200\b", ln):
            module_part = ln[:80]
            break

    # Detecta quadro (SS1, SS2, SS3, SS5, RO, ZUF, ABS)
    m_cab = re.search(r"\b(SS[1-9]|RO|ZUF|ABS)\b", " ".join(lines[:35]))
    cabinet = m_cab.group(1) if m_cab else ""

    # No layout EPLAN =UESI, os blocos de pino aparecem próximos ao endereço (ex: E2.1 / =SS1/80.2 / =SS1-41B1:OI / FEHLER SCHUTZTUER T1)
    # Varre com janela local em torno de cada token que casa com endereço I/O (E2.0, A180.0, etc.)
    for idx, ln in enumerate(lines):
        # Endereço pode vir isolado ou com número de canal ao lado
        tok = ln.split()[0]
        if not RE_IO_ADDR.match(tok):
            continue
        io_addr = tok

        # Janela de 5 linhas anteriores e 4 posteriores (no EPLAN =UESI a descrição e ref vêm logo acima ou abaixo)
        win_prev = lines[max(0, idx - 4) : idx]
        win_next = lines[idx + 1 : min(len(lines), idx + 5)]

        # Prioriza janela imediatamente anterior (padrão observado em =UESI/1: desc, pin, ref, channel, E2.x)
        # mas suporta também ordem posterior
        eplan_ref = ""
        device_pin = ""
        desc_candidates: List[str] = []

        # Se a linha anterior imediata é um dígito (nº do borne do cartão) e antes vem =SS1/80.x -> ordem reversa (acima)
        search_seq = list(reversed(win_prev)) if (win_prev and any("/" in x and x.startswith("=") for x in win_prev)) else win_next

        for item in search_seq:
            if RE_IO_ADDR.match(item.split()[0]):
                break
            first = item.split()[0]
            if not eplan_ref and re.match(r"^=[A-Za-z0-9_+.-]+/\d", first):
                eplan_ref = first
            elif not device_pin and (":" in first and (first.startswith("=") or first.startswith("-") or first.startswith("+"))):
                device_pin = first
            elif not re.match(r"^\d{1,3}$", item) and len(item) >= 3:
                if not item.startswith("=") and "INV. NR" not in item and "ROHRKAT" not in item:
                    desc_candidates.append(item)

        description_de = " ".join(desc_candidates[:2]).strip()[:180]
        if eplan_ref or device_pin or description_de:
            rows.append(
                (
                    pdf_page,
                    eplan_page_id,
                    cabinet,
                    module_part,
                    io_addr,
                    eplan_ref,
                    device_pin,
                    description_de,
                )
            )
    return rows


def parse_klemmenplan_rows(page: pymupdf.Page, pdf_page: int, eplan_page_id: str) -> List[Tuple]:
    """Extrai conexões de bornes (From-To) de páginas KLEMMENPLAN usando coordenadas espaciais."""
    words = page.get_text("words")
    if not words:
        return []

    # Encontra linha de cabeçalho "KLEMME" para identificar a tabela
    header_y = None
    col_x: Dict[str, float] = {}
    for x0, y0, x1, y1, txt, *_ in words:
        u = txt.upper()
        if u == "KLEMME" and y0 > 80:
            header_y = y0
            col_x["klemme"] = x0
        elif u == "LEISTE" and y0 > 80:
            col_x["leiste"] = x0

    # Extrai nome da régua de bornes (ex.: =RO+RC11-3X1.1 ou =SS2-100X0) e cabo no topo da folha
    lines = [ln.strip() for ln in page.get_text("text").splitlines() if ln.strip()]
    terminal_strip = ""
    cable_name = ""
    cable_type = ""
    for ln in lines:
        if not terminal_strip and re.match(r"^=[A-Za-z0-9_+.-]+-\d*[A-Z]*X[0-9A-Za-z._-]*$", ln):
            terminal_strip = ln
        elif not cable_type and any(k in ln.upper() for k in ("ÖLFLEX", "OELFLEX", "LIYCY", "NYM", "PROFINET", "CAT", "H05", "H07", "UNITRONIC")):
            cable_type = ln[:80]
        elif not cable_name and re.match(r"^-\d*W\d+[A-Za-z0-9._-]*$", ln):
            cable_name = ln

    # Agrupa palavras abaixo do cabeçalho por linha (tolerância Y = 5pt)
    min_y = (header_y + 12.0) if header_y else 180.0
    max_y = page.rect.height - 95.0  # exclui carimbo inferior

    row_buckets: Dict[int, List[Tuple[float, str]]] = defaultdict(list)
    for x0, y0, x1, y1, txt, *_ in words:
        if min_y <= y0 <= max_y:
            bucket = int(round(y0 / 8.0))
            row_buckets[bucket].append((x0, txt))

    rows: List[Tuple] = []
    for bucket in sorted(row_buckets.keys()):
        items = sorted(row_buckets[bucket], key=lambda t: t[0])
        if len(items) < 3:
            continue
        # Ignora linhas que ainda são cabeçalho
        joined = " ".join(t for _, t in items)
        if any(h in joined.upper() for h in ("ZIELBEZEICHNUNG", "KABELTYP", "ANSCHLUSS", "SEITE / SPALTE", "FUNKTIONSTEXT")):
            continue

        # Separa tokens por região X aproximada (esquerda / centro=borne / direita / referência)
        page_w = page.rect.width
        klemme_x = col_x.get("klemme", page_w * 0.42)
        left_toks, mid_toks, right_toks = [], [], []
        eplan_ref = ""
        for x0, txt in items:
            if not eplan_ref and re.match(r"^(?:=[A-Za-z0-9_+.-]+|\+)?/\d+\.\d+", txt):
                eplan_ref = txt
            elif abs(x0 - klemme_x) < 42.0:
                mid_toks.append(txt)
            elif x0 < klemme_x:
                left_toks.append(txt)
            else:
                right_toks.append(txt)

        terminal_no = " ".join(mid_toks).strip()[:30]
        target_left = " ".join(left_toks).strip()[:120]
        target_right = " ".join(right_toks).strip()[:120]

        if not terminal_no and not eplan_ref:
            continue

        # Extrai eventual texto de função longo do target_left/right
        func_text = ""
        if len(target_left) > 35:
            func_text = target_left[:140]

        rows.append(
            (
                pdf_page,
                eplan_page_id,
                terminal_strip,
                terminal_no,
                target_left,
                target_right,
                cable_name,
                cable_type,
                eplan_ref,
                func_text,
            )
        )
    return rows


def parse_bom_rows(page: pymupdf.Page, pdf_page: int, eplan_page_id: str, title: str) -> List[Tuple]:
    """Extrai linhas de BOM (STUECKLISTE / ARTIKELSTUECKLISTE / ARTIKELSUMMENSTUECKLISTE) via agrupamento por linha Y."""
    words = page.get_text("words")
    if not words:
        return []

    bom_type = "ARTIKELSUMMENSTUECKLISTE" if "SUMMEN" in title.upper() else (
        "ARTIKELSTUECKLISTE" if "ARTIKEL" in title.upper() else "STUECKLISTE"
    )

    # Localiza o cabeçalho da tabela (Hersteller / Artikelnummer / Bezeichnung / BMK)
    header_y = None
    cols: Dict[str, float] = {}
    for x0, y0, x1, y1, txt, *_ in words:
        u = txt.upper()
        if y0 > page.rect.height - 100:
            continue
        if u in ("ARTIKELNUMMER", "HERSTELLER", "BEZEICHNUNG", "BESTELLNUMMER", "MENGE", "POS"):
            if header_y is None or y0 > header_y:
                header_y = y0
            cols[u] = x0
        elif "BMK" in u or u == "BENENNUNG":
            cols["BMK"] = x0

    min_y = (header_y + 12.0) if header_y else 145.0
    max_y = page.rect.height - 95.0

    # Agrupa palavras em linhas visuais (faixa de 7pt)
    buckets: Dict[int, List[Tuple[float, str]]] = defaultdict(list)
    for x0, y0, x1, y1, txt, *_ in words:
        if min_y <= y0 <= max_y:
            buckets[int(round(y0 / 7.0))].append((x0, txt))

    known_mfgs = (
        "SIEMENS", "FESTO", "WEIDMUELLER", "WEIDMÜLLER", "PHOENIX", "RITTAL",
        "EUCHNER", "SICK", "PILZ", "BALLUFF", "IFM", "TURCK", "MURR", "LAPP",
        "HARTING", "SCHNEIDER", "EATON", "ABB", "YASKAWA", "FLINTEC", "BORRIES",
        "OMRON", "MICROSCAN", "WAGO", "LENZE", "SEW", "SCHMERSAL", "PEPPERL", "KEYENCE",
    )

    rows: List[Tuple] = []
    for b in sorted(buckets.keys()):
        items = sorted(buckets[b], key=lambda t: t[0])
        if len(items) < 2:
            continue
        line_str = " ".join(t for _, t in items)
        if any(h in line_str.upper() for h in ("ARTIKELNUMMER", "HERSTELLER", "LIEFERANT", "BESTELLNUMMER", "ERP-NUMMER", "F01_004")):
            continue

        bmk = ""
        eplan_ref = ""
        manufacturer = ""
        part_number = ""
        qty = ""
        other_toks: List[str] = []

        for _x0, tok in items:
            u = tok.upper()
            if not eplan_ref and re.match(r"^=[A-Za-z0-9_+.-]+/\d", tok):
                eplan_ref = tok
            elif not bmk and re.match(r"^(?:=[A-Za-z0-9_+.-]+)?-[A-Z0-9][A-Za-z0-9_.:-]{1,}$", tok):
                bmk = tok
            elif not manufacturer and any(u.startswith(m) for m in known_mfgs):
                manufacturer = tok
            elif not qty and re.match(r"^\d{1,4}$", tok):
                qty = tok
            elif not part_number and re.match(r"^[A-Z0-9][A-Z0-9./-]{4,}$", tok) and any(c.isdigit() for c in tok):
                part_number = tok
            else:
                other_toks.append(tok)

        designation = " ".join(other_toks).strip()[:200]
        if part_number or bmk or manufacturer:
            rows.append(
                (
                    pdf_page,
                    eplan_page_id,
                    bom_type,
                    bmk,
                    part_number,
                    manufacturer,
                    designation,
                    "",
                    eplan_ref,
                    qty,
                )
            )
    return rows


def ingest_eplan(conn: sqlite3.Connection) -> Dict[str, int]:
    """Ingere 100% do documento-mestre EPLAN (14-01E422737.pdf)."""
    t0 = time.time()
    doc = pymupdf.open(EPLAN_MASTER_PDF)
    total_pages = len(doc)
    print(f"[EPLAN] Abrindo {EPLAN_MASTER_PDF.name} ({total_pages} páginas)...")

    toc = doc.get_toc(simple=False)
    pages_meta, devices = parse_eplan_toc(toc)
    print(f"[EPLAN] Bookmarks processados: {len(toc)} itens -> {len(pages_meta)} folhas nomeadas, {len(devices)} ocorrências de dispositivos.")

    # Cache de heights para inverter Y de highlight(target_page, [x0,y0,x1,y1])
    page_heights: Dict[int, float] = {i: doc[i].rect.height for i in range(total_pages)}

    # Cache de xref -> string para evitar re-leitura desnecessária
    xref_cache: Dict[int, str] = {}

    def get_xref_str(xref: int) -> str:
        val = xref_cache.get(xref)
        if val is None:
            val = doc.xref_object(xref, compressed=False)
            xref_cache[xref] = val
        return val

    page_rows = []
    link_rows = []
    io_rows = []
    term_rows = []
    bom_rows = []
    links_with_highlight = 0
    cross_page_links = 0

    for p_idx in range(total_pages):
        pdf_page = p_idx + 1
        page = doc[p_idx]
        rect = page.rect

        page_id, func_group, title = pages_meta.get(pdf_page, (f"/{pdf_page}", "=ROOT", ""))
        page_type, domain = classify_eplan_page(func_group, title)

        # Extração vetorial limpa (remove ruído de caminhos de imagem Y:\EPLAN\... e \\192.168...)
        raw_text = page.get_text("text")
        clean_lines = [
            ln.strip()
            for ln in raw_text.splitlines()
            if ln.strip() and not ln.strip().startswith(("Y:\\EPLAN", "\\\\192.168."))
        ]
        full_text = "\n".join(clean_lines)

        page_rows.append(
            (pdf_page, page_id, func_group, title, page_type, domain, rect.width, rect.height, full_text)
        )

        # Extrai palavras 1x por página para associar rótulos aos links
        words = page.get_text("words")

        # Extrai todos os links `/Subtype /Link` + parse do JS highlight(target_page, [x0, y0_pdf, x1, y1_pdf])
        for lk in page.get_links():
            src_rect: pymupdf.Rect = lk["from"]
            dst_idx = lk.get("page", -1)
            dst_page = (dst_idx + 1) if isinstance(dst_idx, int) and dst_idx >= 0 else 0
            dst_x0 = dst_y0 = dst_x1 = dst_y1 = None

            xref = lk.get("xref")
            if xref:
                obj_s = get_xref_str(xref)
                m_a = RE_ACTION_REF.search(obj_s)
                if m_a:
                    a_s = get_xref_str(int(m_a.group(1)))
                    # Verifica highlight direto ou em /Next
                    m_hl = RE_HIGHLIGHT_JS.search(a_s)
                    if not m_hl:
                        m_nxt = RE_NEXT_REF.search(a_s)
                        if m_nxt:
                            nxt_s = get_xref_str(int(m_nxt.group(1)))
                            m_hl = RE_HIGHLIGHT_JS.search(nxt_s)
                    if m_hl:
                        hl_page_idx = int(m_hl.group(1))
                        hx0 = float(m_hl.group(2))
                        hy0_pdf = float(m_hl.group(3))
                        hx1 = float(m_hl.group(4))
                        hy1_pdf = float(m_hl.group(5))
                        if 0 <= hl_page_idx < total_pages:
                            dst_page = hl_page_idx + 1
                            h_dst = page_heights[hl_page_idx]
                            # Converte origem PDF (bottom-left) -> PyMuPDF (top-left)
                            dst_x0 = min(hx0, hx1)
                            dst_x1 = max(hx0, hx1)
                            dst_y0 = h_dst - max(hy0_pdf, hy1_pdf)
                            dst_y1 = h_dst - min(hy0_pdf, hy1_pdf)
                            links_with_highlight += 1

            if dst_page <= 0:
                continue

            is_cross = 1 if dst_page != pdf_page else 0
            if is_cross:
                cross_page_links += 1

            src_label = match_words_in_rect(words, src_rect)
            link_rows.append(
                (
                    pdf_page,
                    src_rect.x0,
                    src_rect.y0,
                    src_rect.x1,
                    src_rect.y1,
                    src_label,
                    dst_page,
                    dst_x0,
                    dst_y0,
                    dst_x1,
                    dst_y1,
                    is_cross,
                )
            )

        # Parsers tabulares especializados por tipo de folha
        if page_type == "plc_io":
            io_rows.extend(parse_uesi_io_rows(page, pdf_page, page_id))
        elif page_type == "terminal_plan":
            term_rows.extend(parse_klemmenplan_rows(page, pdf_page, page_id))
        elif page_type == "bom":
            bom_rows.extend(parse_bom_rows(page, pdf_page, page_id, title))

        if pdf_page % 250 == 0 or pdf_page == total_pages:
            print(
                f"  ... página {pdf_page}/{total_pages} | links={len(link_rows)} "
                f"| I/O={len(io_rows)} | bornes={len(term_rows)} | BOM={len(bom_rows)} ({time.time()-t0:.1f}s)"
            )

    doc.close()

    # Inserção em lote no SQLite
    cur = conn.cursor()
    cur.executemany(
        "INSERT INTO eplan_pages VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", page_rows
    )
    cur.executemany(
        "INSERT INTO eplan_devices(full_tag, func_group, location, bmk, rep_type, eplan_ref, pdf_page) VALUES (?, ?, ?, ?, ?, ?, ?)",
        devices,
    )
    cur.executemany(
        """INSERT INTO eplan_links(
            src_page, src_x0, src_y0, src_x1, src_y1, src_label,
            dst_page, dst_x0, dst_y0, dst_x1, dst_y1, is_cross_page
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        link_rows,
    )
    cur.executemany(
        """INSERT INTO eplan_plc_io(
            pdf_page, eplan_page_id, cabinet, module_part, io_address, eplan_ref, device_pin, description_de
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
        io_rows,
    )
    cur.executemany(
        """INSERT INTO eplan_terminals(
            pdf_page, eplan_page_id, terminal_strip, terminal_no, target_left, target_right,
            cable_name, cable_type, eplan_ref, function_text_de
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        term_rows,
    )
    cur.executemany(
        """INSERT INTO eplan_bom(
            pdf_page, eplan_page_id, bom_type, bmk, part_number, manufacturer,
            designation, function_text_de, eplan_ref, qty
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        bom_rows,
    )

    # Popula índices FTS5 do EPLAN
    cur.execute("INSERT INTO eplan_pages_fts(eplan_pages_fts) VALUES ('rebuild');")
    cur.execute("INSERT INTO eplan_devices_fts(eplan_devices_fts) VALUES ('rebuild');")
    cur.execute("INSERT INTO eplan_plc_io_fts(eplan_plc_io_fts) VALUES ('rebuild');")
    cur.execute("INSERT INTO eplan_terminals_fts(eplan_terminals_fts) VALUES ('rebuild');")
    cur.execute("INSERT INTO eplan_bom_fts(eplan_bom_fts) VALUES ('rebuild');")
    conn.commit()

    page_types = Counter(r[4] for r in page_rows)
    return {
        "eplan_pages": len(page_rows),
        "eplan_bookmarks_total": len(toc),
        "eplan_devices": len(devices),
        "eplan_links": len(link_rows),
        "eplan_links_with_highlight_bbox": links_with_highlight,
        "eplan_links_cross_page": cross_page_links,
        "eplan_plc_io": len(io_rows),
        "eplan_terminals": len(term_rows),
        "eplan_bom": len(bom_rows),
        "page_types": dict(page_types),
        "elapsed_sec": round(time.time() - t0, 1),
    }


def ingest_dx200_alarms(conn: sqlite3.Connection) -> Dict[str, int]:
    """Parser determinístico para as 625 páginas da lista de alarmes Yaskawa DX200."""
    t0 = time.time()
    doc = pymupdf.open(DX200_ALARM_PDF)
    print(f"\n[DX200] Extraindo alarmes de {DX200_ALARM_PDF.name} ({len(doc)} páginas)...")

    alarms: List[Tuple] = []
    current_category = ""
    current: Optional[Dict] = None
    section = ""

    def flush():
        nonlocal current
        if current:
            alarms.append(
                (
                    current["code"],
                    current["subcode"],
                    current["category"],
                    current["title"],
                    "\n".join(current["description"]).strip(),
                    "\n".join(current["remedy"]).strip(),
                    DX200_ALARM_PDF.name,
                    current["pdf_page"],
                )
            )
            current = None

    for p_idx in range(len(doc)):
        pdf_page = p_idx + 1
        text = doc[p_idx].get_text("text")
        for raw_ln in text.splitlines():
            ln = raw_ln.strip()
            if not ln:
                continue
            # Ignora rodapé/cabeçalho repetido
            if ln.startswith("Yaskawa DX200 alarm list") or re.match(r"^Page \d+$", ln):
                continue

            m_cat = RE_DX_CATEGORY.match(ln)
            if m_cat:
                current_category = m_cat.group(1)
                continue

            m_hdr = RE_DX_HEADER.match(ln)
            if m_hdr:
                flush()
                current = {
                    "code": m_hdr.group(1),
                    "subcode": (m_hdr.group(2) or "").strip(),
                    "category": current_category,
                    "title": m_hdr.group(3).strip(),
                    "description": [],
                    "remedy": [],
                    "pdf_page": pdf_page,
                }
                section = "description"
                continue

            if current is None:
                continue

            low = ln.lower()
            if low in ("description:", "content:", "cause:", "meaning:"):
                section = "description"
                continue
            if low in ("remedy:", "remedy / solution:", "countermeasure:"):
                section = "remedy"
                continue

            if section == "remedy":
                current["remedy"].append(ln)
            else:
                current["description"].append(ln)

    flush()
    doc.close()

    cur = conn.cursor()
    cur.executemany(
        """INSERT INTO dx200_alarms(
            code, subcode, category, title, description, remedy, source_doc, pdf_page
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
        alarms,
    )
    cur.execute("INSERT INTO dx200_alarms_fts(dx200_alarms_fts) VALUES ('rebuild');")
    conn.commit()

    unique_codes = len({a[0] for a in alarms})
    return {
        "dx200_pages": len(alarms) and 625 or 0,
        "dx200_alarm_entries": len(alarms),
        "dx200_unique_codes": unique_codes,
        "elapsed_sec": round(time.time() - t0, 1),
    }


def ingest_glossary(conn: sqlite3.Connection) -> int:
    """Popula a tabela De-Para trilíngue (uso interno nos bastidores)."""
    rows = [
        (
            e["categoria"],
            e["termo_pt"],
            e["sinonimos_pt"],
            e["termos_de"],
            e["termos_en"],
            e["prefixos_eplan"],
            e["manual_oem"],
            e["notas_pt"],
        )
        for e in GLOSSARY_ENTRIES
    ]
    cur = conn.cursor()
    cur.executemany(
        """INSERT INTO glossary(
            categoria, termo_pt, sinonimos_pt, termos_de, termos_en, prefixos_eplan, manual_oem, notas_pt
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
        rows,
    )
    cur.execute("INSERT INTO glossary_fts(glossary_fts) VALUES ('rebuild');")
    conn.commit()
    return len(rows)


def generate_validation_crop(conn: sqlite3.Connection) -> Optional[Dict]:
    """Gera 1 recorte PNG em 300 DPI de uma referência cruzada real (Pneumático =PN/10 -> Elétrico =SS5)."""
    cur = conn.cursor()
    # Busca uma referência cruzada real saindo de =PN/10 para uma folha elétrica (=SS5/...) com highlight bbox válido
    row = cur.execute(
        """
        SELECT
            l.src_page, ps.eplan_page_id, ps.title,
            l.src_x0, l.src_y0, l.src_x1, l.src_y1, l.src_label,
            l.dst_page, pd.eplan_page_id, pd.title,
            l.dst_x0, l.dst_y0, l.dst_x1, l.dst_y1
        FROM eplan_links l
        JOIN eplan_pages ps ON ps.pdf_page = l.src_page
        JOIN eplan_pages pd ON pd.pdf_page = l.dst_page
        WHERE ps.eplan_page_id = '=PN/10'
          AND pd.func_group = '=SS5'
          AND l.is_cross_page = 1
          AND l.dst_x0 IS NOT NULL
          AND length(trim(l.src_label)) > 2
        LIMIT 1
        """
    ).fetchone()

    if not row:
        # Fallback: qualquer referência cruzada entre folhas diferentes com highlight válido
        row = cur.execute(
            """
            SELECT
                l.src_page, ps.eplan_page_id, ps.title,
                l.src_x0, l.src_y0, l.src_x1, l.src_y1, l.src_label,
                l.dst_page, pd.eplan_page_id, pd.title,
                l.dst_x0, l.dst_y0, l.dst_x1, l.dst_y1
            FROM eplan_links l
            JOIN eplan_pages ps ON ps.pdf_page = l.src_page
            JOIN eplan_pages pd ON pd.pdf_page = l.dst_page
            WHERE l.is_cross_page = 1 AND l.dst_x0 IS NOT NULL
            LIMIT 1
            """
        ).fetchone()

    if not row:
        return None

    (
        src_page, src_id, src_title, sx0, sy0, sx1, sy1, src_label,
        dst_page, dst_id, dst_title, dx0, dy0, dx1, dy1
    ) = row

    out_path = CROPS_DIR / "validacao_ref_cruzada_300dpi.png"
    render_eplan_crop(
        pdf_page=dst_page,
        bbox=(dx0, dy0, dx1, dy1),
        output_path=out_path,
        padding_pt=120.0,
        dpi=300,
    )
    return {
        "src_page": src_page,
        "src_id": src_id,
        "src_title": src_title,
        "src_label": src_label,
        "dst_page": dst_page,
        "dst_id": dst_id,
        "dst_title": dst_title,
        "dst_bbox": (round(dx0, 1), round(dy0, 1), round(dx1, 1), round(dy1, 1)),
        "crop_path": str(out_path),
    }


def main() -> None:
    total_t0 = time.time()
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    CROPS_DIR.mkdir(parents=True, exist_ok=True)

    conn = init_db(DB_PATH)
    eplan_stats = ingest_eplan(conn)
    dx_stats = ingest_dx200_alarms(conn)
    glossary_count = ingest_glossary(conn)

    # Salva metadados de rastreabilidade
    conn.executemany(
        "INSERT INTO metadata VALUES (?, ?)",
        [
            ("machine_id", "RC1-50P-16001 / VW 14-01E 422737 / INV. NR. 9412722"),
            ("eplan_master_file", EPLAN_MASTER_PDF.name),
            ("eplan_master_revision", "2022-11-23"),
            ("dx200_file", DX200_ALARM_PDF.name),
            ("ui_language", "pt"),
        ],
    )
    conn.commit()

    crop_info = generate_validation_crop(conn)
    conn.close()

    db_size_mb = DB_PATH.stat().st_size / (1024 * 1024)
    print("\n" + "=" * 68)
    print("INGESTÃO FASE 1 CONCLUÍDA COM SUCESSO")
    print("=" * 68)
    print(f"Banco SQLite: {DB_PATH} ({db_size_mb:.2f} MB) | Tempo total: {time.time() - total_t0:.1f}s")
    print(f"EPLAN Páginas:           {eplan_stats['eplan_pages']} ({eplan_stats['page_types']})")
    print(f"EPLAN Bookmarks lidos:   {eplan_stats['eplan_bookmarks_total']}")
    print(f"EPLAN Dispositivos:      {eplan_stats['eplan_devices']}")
    print(f"EPLAN Links totais:      {eplan_stats['eplan_links']} (cruzados: {eplan_stats['eplan_links_cross_page']}, com highlight bbox: {eplan_stats['eplan_links_with_highlight_bbox']})")
    print(f"EPLAN I/O CLP (=UESI):   {eplan_stats['eplan_plc_io']}")
    print(f"EPLAN Bornes (KLEMMEN):  {eplan_stats['eplan_terminals']}")
    print(f"EPLAN BOM (STUECKLISTE): {eplan_stats['eplan_bom']}")
    print(f"DX200 Alarmes extraídos: {dx_stats['dx200_alarm_entries']} entradas ({dx_stats['dx200_unique_codes']} códigos únicos)")
    print(f"Glossário De-Para:       {glossary_count} mapeamentos PT <-> DE <-> EN")
    if crop_info:
        print("\nRecorte 300 DPI de Validação:")
        print(f"  Origem:  {crop_info['src_id']} (PDF p.{crop_info['src_page']}) | Tag/Label: {crop_info['src_label']!r}")
        print(f"  Destino: {crop_info['dst_id']} (PDF p.{crop_info['dst_page']} — {crop_info['dst_title']}) | bbox={crop_info['dst_bbox']}")
        print(f"  Arquivo: {crop_info['crop_path']}")


if __name__ == "__main__":
    main()
