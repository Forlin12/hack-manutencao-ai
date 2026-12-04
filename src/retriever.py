"""Motor de Recuperação Ultrarrápido (Grafo EPLAN + Alarmes Determinísticos + BM25 Multilíngue + Recorte 300 DPI).

Toda a tradução PT -> DE/EN ocorre internamente via Glossário De-Para para consultar os esquemas
EPLAN (DE) e manuais OEM (DE/EN), devolvendo evidências estruturadas com rastreabilidade exata.
"""

from __future__ import annotations

import re
import sqlite3
import time
from dataclasses import dataclass, field
from contextlib import closing
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

import pymupdf

from src.config import CROPS_DIR, DB_PATH, EPLAN_MASTER_PDF
from src.eplan_cropper import render_eplan_crop, render_eplan_full_page


STOPWORDS_PT = {
    "o", "a", "os", "as", "um", "uma", "de", "do", "da", "dos", "das", "em", "no", "na",
    "nos", "nas", "para", "por", "com", "sem", "que", "esta", "está", "nao", "não", "ao",
    "fim", "depois", "apos", "após", "quando", "como", "qual", "quais", "erro", "alarme",
    "falha", "avaria", "problema", "maquina", "máquina", "aparece", "mostra", "segundos",
    "minuto", "minutos", "esta", "estao", "estão", "foi", "tem", "ter", "pode", "fazer",
    "verificar", "meu", "minha", "aqui", "hoje", "agora", "ele", "ela", "isso", "este", "esta",
}

RE_DX200_CODE = re.compile(r"\b(\d{4})\b")
RE_DRIVE_CODE = re.compile(r"\b(F0?\d{1,3}|A(?:1[0-9]|[1-9])|3RM1|PLC-BF|PLC-SF)\b", re.I)
RE_IO_ADDR = re.compile(r"\b([EAQI]\d+\.\d+)\b", re.I)
RE_EPLAN_PAGE = re.compile(r"(=(?:SS[1-9]|PN|RO|ZUF|ABS|UESI|ALG|INH|ZUF\+PN|ABS\+PN)/[A-Za-z0-9_.]+)", re.I)
RE_EPLAN_TAG = re.compile(r"(=[A-Za-z0-9_+]+-[A-Za-z0-9_.:]+|\b\d{1,3}[A-Z]{1,3}\d+[A-Z0-9]*\b)")


def _sanitize_fts_tokens(tokens: List[str], max_tokens: int = 12) -> str:
    """Monta expressão FTS5 segura (OR entre tokens alfanuméricos limpos)."""
    cleaned: List[str] = []
    seen: Set[str] = set()
    for raw in tokens:
        for tok in re.findall(r"[A-Za-z0-9À-ÿ_.-]{2,}", raw):
            low = tok.lower()
            if low in STOPWORDS_PT or len(low) < 2:
                continue
            # Evita operadores FTS5 reservados
            if low in ("and", "or", "not", "near"):
                continue
            if low not in seen:
                seen.add(low)
                # Aspas protegem pontos/hífens (ex: "E180.0", "3RM1", "FT-10")
                safe = tok.replace('"', "")
                cleaned.append(f'"{safe}"')
                if len(cleaned) >= max_tokens:
                    break
        if len(cleaned) >= max_tokens:
            break
    return " OR ".join(cleaned)


def _normalize_drive_code(code: str) -> List[str]:
    """Normaliza variações como F023 <-> F23 e F008 <-> F08."""
    u = code.upper().strip()
    variants = [u]
    m = re.match(r"^F0*(\d+)$", u)
    if m:
        num = int(m.group(1))
        variants.extend([f"F{num:02d}", f"F{num:03d}", f"F{num}"])
    return list(dict.fromkeys(variants))


def extract_signals(conn: sqlite3.Connection, query_pt: str) -> Dict[str, Any]:
    """Extrai códigos exatos, tags EPLAN e expande sintomas PT -> DE/EN via Glossário."""
    dx_codes = list(dict.fromkeys(RE_DX200_CODE.findall(query_pt)))
    drive_codes_raw = list(dict.fromkeys(c.upper() for c in RE_DRIVE_CODE.findall(query_pt)))
    drive_codes: List[str] = []
    for c in drive_codes_raw:
        drive_codes.extend(_normalize_drive_code(c))
    drive_codes = list(dict.fromkeys(drive_codes))

    io_addrs = list(dict.fromkeys(a.upper() for a in RE_IO_ADDR.findall(query_pt)))
    eplan_pages = list(dict.fromkeys(p.upper() for p in RE_EPLAN_PAGE.findall(query_pt)))

    # Tags EPLAN (ex.: =SS5-180BE0R, 190BD1V, 10Y1, 20Q1), excluindo códigos já capturados
    raw_tags = RE_EPLAN_TAG.findall(query_pt)
    tags = []
    for t in raw_tags:
        tu = t.upper()
        if tu in dx_codes or tu in drive_codes or tu in io_addrs:
            continue
        if re.fullmatch(r"\d+[A-Z]?", tu):
            continue
        if tu not in tags:
            tags.append(tu)

    # Expansão multilíngue nos bastidores via tabela glossary_fts
    fts_q = _sanitize_fts_tokens([query_pt], max_tokens=10)
    glossary_hits = []
    if fts_q:
        try:
            glossary_hits = conn.execute(
                """
                SELECT g.categoria, g.termo_pt, g.termos_de, g.termos_en,
                       g.prefixos_eplan, g.manual_oem, g.notas_pt
                FROM glossary_fts f
                JOIN glossary g ON g.id = f.rowid
                WHERE glossary_fts MATCH ?
                ORDER BY bm25(glossary_fts)
                LIMIT 4
                """,
                (fts_q,),
            ).fetchall()
        except sqlite3.OperationalError:
            glossary_hits = []

    de_terms: List[str] = []
    en_terms: List[str] = []
    eplan_prefixes: List[str] = []
    target_manuals: List[str] = []
    glossary_notes: List[str] = []

    for cat, termo_pt, t_de, t_en, pref, man, nota in glossary_hits:
        de_terms.extend([x.strip() for x in t_de.split(",") if x.strip()])
        en_terms.extend([x.strip() for x in t_en.split(",") if x.strip()])
        eplan_prefixes.extend([x.strip() for x in pref.split(",") if x.strip()])
        if man and man not in target_manuals:
            target_manuals.append(man)
        glossary_notes.append(f"{termo_pt}: {nota}")

    # Detecta menção direta a quadros/grupos funcionais (ex.: SS1, SS2, SS3, SS5, ZUF, ABS, RO)
    ql = query_pt.lower()
    target_groups = list(
        dict.fromkeys(
            f"={m.upper()}"
            for m in re.findall(r"\b(SS[1-9]|ZUF|ABS|RO|UESI|PN)\b", query_pt, re.I)
        )
    )
    if any(k in ql for k in ("robô", "robo", "robôs", "robos", "dx200", "yaskawa")):
        if "=RO" not in target_groups:
            target_groups.append("=RO")

    # Detecta menção direta a parada de segurança / display U ou SF/BF do CLP
    if any(k in ql for k in ("led sf", "system fault", "passiva", "cartao vermelho", "cartão vermelho")):
        if "PLC-SF" not in drive_codes:
            drive_codes.append("PLC-SF")
    if any(k in ql for k in ("led bf", "bus fault", "perda profinet", "falha profinet", "sem comunicação profinet")):
        if "PLC-BF" not in drive_codes:
            drive_codes.append("PLC-BF")
    if any(k in ql for k in ("3rm1", "motorstarter", "partida motor", "esteira", "transportador")):
        if "3RM1-OVERLOAD" not in drive_codes:
            drive_codes.append("3RM1-OVERLOAD")
    if any(k in ql for k in ("display u", "mostrando u", "sto ativo", "safe torque off", "parada segura servodrive")):
        if "U" not in drive_codes:
            drive_codes.insert(0, "U")

    return {
        "dx_codes": dx_codes,
        "drive_codes": drive_codes,
        "io_addrs": io_addrs,
        "eplan_pages": eplan_pages,
        "tags": tags,
        "target_groups": target_groups,
        "de_terms": list(dict.fromkeys(de_terms))[:18],
        "en_terms": list(dict.fromkeys(en_terms))[:14],
        "eplan_prefixes": list(dict.fromkeys(eplan_prefixes))[:12],
        "target_manuals": target_manuals,
        "glossary_notes": glossary_notes,
    }


def _expand_prefix_range(prefix: str) -> List[str]:
    """Expande faixas como '=PN/9..13' ou '=SS5/20..22' para busca SQL."""
    m = re.match(r"^(=[A-Za-z0-9_+]+)/(\d+)\.\.(\d+)$", prefix.strip())
    if m:
        grp, a, b = m.group(1), int(m.group(2)), int(m.group(3))
        if b - a <= 20:
            return [f"{grp}/{i}" for i in range(a, b + 1)]
        return [grp]
    return [prefix.strip()]


def _find_tag_bbox_on_page(pdf_page: int, keywords: List[str]) -> Optional[Tuple[float, float, float, float]]:
    """Localiza o retângulo exato de uma tag/termo na página vetorial do EPLAN via PyMuPDF."""
    if not keywords:
        return None
    with pymupdf.open(EPLAN_MASTER_PDF) as doc:
        page = doc[pdf_page - 1]
        for kw in keywords:
            if not kw or len(kw) < 2:
                continue
            rects = page.search_for(kw)
            if rects:
                r = rects[0]
                return (r.x0, r.y0, r.x1, r.y1)
        # Fallback: centro útil do esquema (evitando carimbo inferior)
        pr = page.rect
        return (pr.width * 0.25, pr.height * 0.20, pr.width * 0.75, pr.height * 0.75)


def retrieve_context(
    query_pt: str,
    generate_crops: bool = True,
    max_crops: int = 2,
    db_path: Path = DB_PATH,
) -> Dict[str, Any]:
    """Executa busca multi-domínio completa em paralelo lógico no SQLite + recortes 300 DPI."""
    t_start = time.perf_counter()
    with closing(sqlite3.connect(str(db_path), timeout=10.0)) as conn:
        conn.row_factory = sqlite3.Row
        return _retrieve_with_conn(conn, query_pt, generate_crops, max_crops, t_start)


def _retrieve_with_conn(
    conn: sqlite3.Connection,
    query_pt: str,
    generate_crops: bool,
    max_crops: int,
    t_start: float,
) -> Dict[str, Any]:
    signals = extract_signals(conn, query_pt)

    # -------------------------------------------------------------------------
    # 1. ALARMES DETERMINÍSTICOS (DX200 + SEW MDX61B + Siemens S7/3RM1 + Rittal A1..A19)
    # -------------------------------------------------------------------------
    dx_hits: List[Dict] = []
    for code in signals["dx_codes"]:
        rows = conn.execute(
            "SELECT code, subcode, category, title, description, remedy, source_doc, pdf_page "
            "FROM dx200_alarms WHERE code = ? LIMIT 6",
            (code,),
        ).fetchall()
        dx_hits.extend([dict(r) for r in rows])

    # Se não achou código exato mas a pergunta fala de robô, busca por sintoma no FTS5 do DX200
    if not dx_hits and any(k in query_pt.lower() for k in ("robô", "robo", "dx200", "yaskawa", "colis", "motoman")):
        fts_dx = _sanitize_fts_tokens(signals["en_terms"] + [query_pt], max_tokens=8)
        if fts_dx:
            try:
                rows = conn.execute(
                    """
                    SELECT a.code, a.subcode, a.category, a.title, a.description, a.remedy, a.source_doc, a.pdf_page
                    FROM dx200_alarms_fts f
                    JOIN dx200_alarms a ON a.id = f.rowid
                    WHERE dx200_alarms_fts MATCH ?
                    ORDER BY bm25(dx200_alarms_fts)
                    LIMIT 4
                    """,
                    (fts_dx,),
                ).fetchall()
                dx_hits.extend([dict(r) for r in rows])
            except sqlite3.OperationalError:
                pass

    drive_hits: List[Dict] = []
    seen_dpf: Set[int] = set()
    for dcode in signals["drive_codes"]:
        du = dcode.upper()
        if len(du) <= 2 and not du.startswith(("A", "F")):
            # Códigos de 1 caractere como 'U' (STO): apenas match exato em code!
            rows = conn.execute(
                "SELECT * FROM drive_plc_faults WHERE upper(code) = ? LIMIT 4",
                (du,),
            ).fetchall()
        else:
            rows = conn.execute(
                """
                SELECT * FROM drive_plc_faults
                WHERE upper(code) = ? OR (',' || upper(aliases) || ',') LIKE ?
                ORDER BY CASE WHEN upper(code) = ? THEN 0 ELSE 1 END
                LIMIT 4
                """,
                (du, f"%,{du},%", du),
            ).fetchall()
        for r in rows:
            if r["id"] not in seen_dpf:
                seen_dpf.add(r["id"])
                drive_hits.append(dict(r))

    ql_dpf = query_pt.lower()
    mentions_drive_or_plc = any(
        k in ql_dpf
        for k in (
            "sew", "movidrive", "inversor", "servodrive", "drive", "3rm1", "motorstarter",
            "clp", "plc", "profinet", "rittal", "climatizador", "sobrecarga", "led ",
            "temperatura", "aquecimento", "esteira", "transportador",
        )
    )
    if not drive_hits and (mentions_drive_or_plc or not signals["glossary_notes"]):
        fts_dpf = _sanitize_fts_tokens([query_pt] + signals["de_terms"][:4] + signals["en_terms"][:4], max_tokens=10)
        if fts_dpf:
            try:
                rows = conn.execute(
                    """
                    SELECT d.*
                    FROM drive_plc_faults_fts f
                    JOIN drive_plc_faults d ON d.id = f.rowid
                    WHERE drive_plc_faults_fts MATCH ?
                    ORDER BY bm25(drive_plc_faults_fts)
                    LIMIT 3
                    """,
                    (fts_dpf,),
                ).fetchall()
                for r in rows:
                    if r["id"] not in seen_dpf:
                        seen_dpf.add(r["id"])
                        drive_hits.append(dict(r))
            except sqlite3.OperationalError:
                pass

    # -------------------------------------------------------------------------
    # 2. GRAFO EPLAN (Dispositivos + I/O CLP + Bornes + Páginas + Links Cruzados)
    # -------------------------------------------------------------------------
    eplan_devices: List[Dict] = []
    eplan_io: List[Dict] = []
    eplan_terminals: List[Dict] = []
    eplan_bom: List[Dict] = []
    eplan_pages_hits: List[Dict] = []
    candidate_pages: List[int] = []

    # 2a. Lookup direto por tags EPLAN (incluindo sufixo BMK após '-' para casar '=SS5-190BD1V' com '=SS5-BD:190BD1V')
    for tag in signals["tags"][:6]:
        bmk_core = tag.split("-")[-1] if "-" in tag else tag
        rows = conn.execute(
            """
            SELECT d.full_tag, d.func_group, d.bmk, d.rep_type, d.eplan_ref, d.pdf_page,
                   p.eplan_page_id, p.title, p.page_type
            FROM eplan_devices d
            JOIN eplan_pages p ON p.pdf_page = d.pdf_page
            WHERE upper(d.full_tag) LIKE ? OR upper(d.bmk) LIKE ? OR upper(d.bmk) LIKE ?
            ORDER BY CASE WHEN p.page_type IN ('pneumatic','electrical','robot') THEN 0 ELSE 1 END
            LIMIT 8
            """,
            (f"%{tag}%", f"%{tag}%", f"%{bmk_core}%"),
        ).fetchall()
        for r in rows:
            eplan_devices.append(dict(r))
            if r["pdf_page"] not in candidate_pages:
                candidate_pages.append(r["pdf_page"])

        # Busca direta também nos rótulos dos 173k links (ex.: '=SS5-190BD1V')
        lk_tag_rows = conn.execute(
            """
            SELECT DISTINCT l.src_page, l.dst_page
            FROM eplan_links l
            JOIN eplan_pages p ON p.pdf_page = l.dst_page
            WHERE (upper(l.src_label) LIKE ? OR upper(l.src_label) LIKE ?)
              AND p.page_type NOT IN ('bom', 'toc')
            LIMIT 4
            """,
            (f"%{tag}%", f"%{bmk_core}%"),
        ).fetchall()
        for lr in lk_tag_rows:
            for pno in (lr["src_page"], lr["dst_page"]):
                if pno not in candidate_pages:
                    candidate_pages.append(pno)

        bom_r = conn.execute(
            "SELECT bmk, part_number, manufacturer, designation, eplan_ref, pdf_page, eplan_page_id "
            "FROM eplan_bom WHERE upper(bmk) LIKE ? OR upper(bmk) LIKE ? LIMIT 4",
            (f"%{tag}%", f"%{bmk_core}%"),
        ).fetchall()
        eplan_bom.extend([dict(r) for r in bom_r])

        trm_r = conn.execute(
            "SELECT terminal_strip, terminal_no, target_left, target_right, cable_name, eplan_ref, pdf_page, eplan_page_id "
            "FROM eplan_terminals WHERE upper(target_left) LIKE ? OR upper(target_right) LIKE ? OR upper(terminal_strip) LIKE ? LIMIT 6",
            (f"%{bmk_core}%", f"%{bmk_core}%", f"%{bmk_core}%"),
        ).fetchall()
        eplan_terminals.extend([dict(r) for r in trm_r])

    # 2b. Lookup direto por endereços de E/S do CLP (ex.: E180.0, E2.1, A180.0)
    for addr in signals["io_addrs"][:6]:
        rows = conn.execute(
            "SELECT * FROM eplan_plc_io WHERE upper(io_address) = ? LIMIT 6", (addr,)
        ).fetchall()
        for r in rows:
            eplan_io.append(dict(r))
            if r["pdf_page"] not in candidate_pages:
                candidate_pages.append(r["pdf_page"])
            # Também resolve a página de destino citada em eplan_ref (ex.: =SS5/180.0 -> =SS5/180)
            if r["eplan_ref"]:
                base_id = re.sub(r"\.\d+$", "", r["eplan_ref"])
                pr = conn.execute(
                    "SELECT pdf_page FROM eplan_pages WHERE eplan_page_id = ? LIMIT 1", (base_id,)
                ).fetchone()
                if pr and pr["pdf_page"] not in candidate_pages:
                    candidate_pages.append(pr["pdf_page"])

    # 2c. Ranqueamento inteligente de páginas EPLAN por intersecção de termos no TÍTULO + grupo funcional (quadro)
    #     antes do FTS5 genérico — resolve com precisão consultas como "PROFINET SS2", "bornes MGB", "DI/DO robô 1", etc.
    seen_pages: Set[int] = set(candidate_pages)
    # Primeiro adiciona páginas explícitas digitadas pelo técnico (ex.: '=PN/10')
    for pid in signals["eplan_pages"][:6]:
        rows = conn.execute(
            "SELECT pdf_page, eplan_page_id, func_group, title, page_type, domain "
            "FROM eplan_pages WHERE upper(eplan_page_id) = ? LIMIT 2",
            (pid.upper(),),
        ).fetchall()
        for r in rows:
            if r["pdf_page"] not in seen_pages:
                seen_pages.add(r["pdf_page"])
                eplan_pages_hits.append(dict(r))
                candidate_pages.append(r["pdf_page"])

    # Mapeamento rápido de palavras-chave PT -> raízes de títulos EPLAN (DE) para scoring determinístico
    ql_all = query_pt.lower()
    pt_to_title_roots = [
        (("profinet", "rede"), ["PROFINET"]),
        (("io-link", "iolink", "garra servo", "servogreifer"), ["IO-LINK", "SERVOGREIFER"]),
        (("laser", "laserscanner"), ["SICHERHEITSLASERSCANNER", "LASERSCANNER"]),
        (("chave seletora", "rearme", "schluesselschalter"), ["SCHLUSSELSCHALTER", "SCHUTZTUEREN"]),
        (("mgb", "porta de segurança", "portas de segurança", "porta segurança"), ["MGB", "SCHUTZTUER"]),
        (("porta elevatória", "porta elevatoria", "hubtuer"), ["HUBTUER"]),
        (("emergência", "emergencia", "not-halt", "not-aus"), ["NOT-HALT", "NOT-AUS", "GRUPPENABSCHALTUNG"]),
        (("desligamento em grupo", "grupos", "gruppenabschaltung"), ["GRUPPENABSCHALTUNG"]),
        (("di/do", "entradas e saídas", "entradas e saidas"), ["DI/DO", "DIGITALEINGAENGE", "DIGITALAUSGAENGE"]),
        (("válvula individual", "valvula individual", "válvulas pneumáticas", "valvulas pneumaticas", "garra"), ["EINZELVENTIL"]),
        (("alimentação das ilhas", "alimentacao das ilhas", "24v na alimentação das ilhas", "ilhas de válvulas 1, 2 e 3"), ["24V VENTILINSELN EINSPEISEN"]),
        (("fusíveis", "fusiveis", "24vdc", "distribuição"), ["SICHERUNGEN", "24VDC"]),
        (("régua de bornes", "regua de bornes", "bornes de sinais", "bornes das portas"), ["KLEMMLEISTE", "KLEMMEN"]),
        (("nio", "reprovad"), ["NIO BAND", "BAND NIO"]),
        (("austragbaender", "esteira de saída", "esteira de saida"), ["AUSTRAGBAENDER"]),
        (("proteção de motor", "protecao de motor", "motorschutzkontrolle"), ["MOTORSCHUTZKONTROLLE"]),
        (("mesa giratória", "mesa giratoria", "drehteller"), ["DREHTELLER"]),
        (("colisão", "colisao"), ["KOLLISIONSSCHUTZ"]),
        (("unidade de conservação", "unidade de conservacao", "lubrifil", "pressão de ar", "pressao de ar"), ["WARTUNGSEINHEIT DRUCKLUFT"]),
        (("ar comprimido", "ar de comando", "pneumátic", "pneumatic"), ["DRUCKLUFT", "STEUERLUFT"]),
        (("ilha de válvulas 3", "ilha 3", "ferramentas"), ["VENTILINSEL 3"]),
        (("ilha de válvulas 2", "ilha 2", "manta"), ["VENTILINSEL 2"]),
        (("ilha de válvulas 1", "ilha 1", "gravador", "carimbador"), ["VENTILINSEL 1"]),
        (("climatizador", "ar-condicionado", "ar condicionado", "rittal"), ["KLIMAGERAET", "KLIMAGER"]),
        (("flintec", "balança", "balanca", "força", "forca"), ["FLINTEC", "WAAGE"]),
        (("scanner", "leitor"), ["SCANNER"]),
        (("alimentação", "alimentacao", "transportador", "esteira"), ["BAENDER", "ZUFUEHRUNG", "MOTORSTARTER"]),
    ]

    title_roots: List[str] = []
    for triggers, roots in pt_to_title_roots:
        if any(tr in ql_all for tr in triggers):
            for rt in roots:
                if rt not in title_roots:
                    title_roots.append(rt)

    # Também inclui tokens técnicos explícitos da pergunta do usuário (>= 3 chars)
    query_tech_tokens = [
        tok.upper()
        for tok in re.findall(r"[A-Za-z0-9/+-]{3,}", query_pt)
        if tok.lower() not in STOPWORDS_PT and tok.upper() not in ("ERRO", "FALHA", "ALARME", "ONDE", "QUAL", "COMO", "PARA", "FICA", "ESTA", "QUADRO")
    ]
    all_title_terms = list(dict.fromkeys(title_roots + query_tech_tokens[:10]))

    if all_title_terms or signals["target_groups"]:
        cand_rows = conn.execute(
            """
            SELECT pdf_page, eplan_page_id, func_group, title, page_type, domain
            FROM eplan_pages
            WHERE page_type IN ('electrical', 'pneumatic', 'plc_io', 'robot', 'overview', 'terminal_plan')
              AND upper(title) NOT LIKE '%AUFBAU%'
              AND upper(title) NOT LIKE '%LEGENDE%'
              AND upper(eplan_page_id) NOT LIKE '%/400%'
              AND upper(eplan_page_id) NOT LIKE '%/401%'
              AND upper(eplan_page_id) NOT LIKE '%/403%'
              AND upper(eplan_page_id) NOT LIKE '%/404%'
            """
        ).fetchall()
        scored_pages = []
        tgroups = set(signals["target_groups"])
        wants_klemmenplan = "klemmenplan" in ql_all or "3x1" in ql_all
        for r in cand_rows:
            title_u = (r["title"] or "").upper()
            pid_u = (r["eplan_page_id"] or "").upper()
            fg_u = (r["func_group"] or "").upper()
            score = 0.0
            for rt in title_roots:
                if rt in title_u:
                    score += 8.0
            for tok in query_tech_tokens[:10]:
                if len(tok) >= 3 and (tok in title_u or tok == fg_u.lstrip("=")):
                    score += 4.5
            # Bônus forte quando o quadro/grupo funcional pedido pelo técnico casa com a página ou título
            if tgroups:
                if fg_u in tgroups or any(g.lstrip("=") in title_u for g in tgroups):
                    if score > 0:
                        score += 7.0
                # Caso especial: =PN/4 (ROBOTER 1) e =PN/5 (ROBOTER 2) quando fala de robô + pneumática
                if "=RO" in tgroups and "ROBOTER" in title_u:
                    score += 5.0
            # Penaliza páginas genéricas KLEMMENPLAN (5000+) quando não foram pedidas explicitamente
            if r["page_type"] == "terminal_plan" and not wants_klemmenplan:
                score -= 6.0
            if score >= 7.0:
                scored_pages.append((score, r))
        scored_pages.sort(key=lambda x: (-x[0], x[1]["pdf_page"]))
        for _sc, r in scored_pages[:6]:
            if r["pdf_page"] not in seen_pages:
                seen_pages.add(r["pdf_page"])
                eplan_pages_hits.append(dict(r))
                candidate_pages.append(r["pdf_page"])

    # FTS5 complementar (priorizando tokens da pergunta antes dos termos genéricos do glossário!)
    fts_eplan = _sanitize_fts_tokens(signals["tags"] + [query_pt] + title_roots + signals["de_terms"], max_tokens=16)
    if fts_eplan:
        try:
            p_rows = conn.execute(
                """
                SELECT p.pdf_page, p.eplan_page_id, p.func_group, p.title, p.page_type, p.domain
                FROM eplan_pages_fts f
                JOIN eplan_pages p ON p.pdf_page = f.rowid
                WHERE eplan_pages_fts MATCH ?
                  AND p.page_type IN ('electrical', 'pneumatic', 'plc_io', 'robot', 'overview')
                  AND upper(p.title) NOT LIKE '%AUFBAU%'
                  AND upper(p.title) NOT LIKE '%LEGENDE%'
                  AND upper(p.eplan_page_id) NOT LIKE '%/400%'
                  AND upper(p.eplan_page_id) NOT LIKE '%/401%'
                  AND upper(p.eplan_page_id) NOT LIKE '%/403%'
                  AND upper(p.eplan_page_id) NOT LIKE '%/404%'
                ORDER BY bm25(eplan_pages_fts, 1.0, 1.0, 8.0, 1.0)
                LIMIT 6
                """,
                (fts_eplan,),
            ).fetchall()
            for r in p_rows:
                if r["pdf_page"] not in seen_pages:
                    seen_pages.add(r["pdf_page"])
                    eplan_pages_hits.append(dict(r))
                    candidate_pages.append(r["pdf_page"])
        except sqlite3.OperationalError:
            pass

    # 2d. Complementa com prefixos do glossário e das falhas de drive/CLP
    all_prefixes = list(signals["eplan_prefixes"])
    for dh in drive_hits[:2]:
        if dh.get("eplan_pages"):
            all_prefixes.extend([x.strip() for x in dh["eplan_pages"].split(",") if x.strip()])

    expanded_ids: List[str] = []
    for pref in all_prefixes:
        expanded_ids.extend(_expand_prefix_range(pref))

    for pid in expanded_ids[:16]:
        if "/" in pid:
            rows = conn.execute(
                "SELECT pdf_page, eplan_page_id, func_group, title, page_type, domain "
                "FROM eplan_pages WHERE upper(eplan_page_id) = ? LIMIT 2",
                (pid.upper(),),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT pdf_page, eplan_page_id, func_group, title, page_type, domain "
                "FROM eplan_pages WHERE upper(func_group) = ? AND page_type NOT IN ('bom','toc') LIMIT 3",
                (pid.upper(),),
            ).fetchall()
        for r in rows:
            if r["pdf_page"] not in seen_pages:
                seen_pages.add(r["pdf_page"])
                eplan_pages_hits.append(dict(r))
                candidate_pages.append(r["pdf_page"])

    if fts_eplan:
        if len(eplan_io) < 6:
            try:
                io_fts_rows = conn.execute(
                    """
                    SELECT i.*
                    FROM eplan_plc_io_fts f
                    JOIN eplan_plc_io i ON i.id = f.rowid
                    WHERE eplan_plc_io_fts MATCH ?
                    ORDER BY bm25(eplan_plc_io_fts)
                    LIMIT 6
                    """,
                    (fts_eplan,),
                ).fetchall()
                existing_io_ids = {x["id"] for x in eplan_io if "id" in x}
                for r in io_fts_rows:
                    if r["id"] not in existing_io_ids:
                        eplan_io.append(dict(r))
            except sqlite3.OperationalError:
                pass

    # Garante que páginas =UESI/... dos I/Os encontrados entrem na lista de páginas relevantes
    for io in eplan_io[:4]:
        io_pno = io.get("pdf_page")
        if io_pno and io_pno not in candidate_pages:
            candidate_pages.append(io_pno)

    # Preserva estritamente a ordem de prioridade de `candidate_pages` (tags exatas -> I/O -> FTS circuito -> prefixos)
    ordered_pages: List[Dict] = []
    by_pno = {x["pdf_page"]: x for x in eplan_pages_hits}
    for pno in candidate_pages[:10]:
        if pno in by_pno:
            ordered_pages.append(by_pno[pno])
        else:
            pr = conn.execute(
                "SELECT pdf_page, eplan_page_id, func_group, title, page_type, domain "
                "FROM eplan_pages WHERE pdf_page = ?",
                (pno,),
            ).fetchone()
            if pr:
                ordered_pages.append(dict(pr))
    eplan_pages_hits = ordered_pages

    # 2e. Travessia de 1 salto no Grafo de Referências Cruzadas (eplan_links com highlight bbox!)
    cross_links: List[Dict] = []
    if candidate_pages:
        top_src = candidate_pages[:4]
        placeholders = ",".join("?" for _ in top_src)
        l_rows = conn.execute(
            f"""
            SELECT
                l.src_page, ps.eplan_page_id AS src_id, ps.title AS src_title, l.src_label,
                l.src_x0, l.src_y0, l.src_x1, l.src_y1,
                l.dst_page, pd.eplan_page_id AS dst_id, pd.title AS dst_title, pd.page_type AS dst_type,
                l.dst_x0, l.dst_y0, l.dst_x1, l.dst_y1
            FROM eplan_links l
            JOIN eplan_pages ps ON ps.pdf_page = l.src_page
            JOIN eplan_pages pd ON pd.pdf_page = l.dst_page
            WHERE l.src_page IN ({placeholders})
              AND l.is_cross_page = 1
              AND l.dst_x0 IS NOT NULL
              AND pd.page_type NOT IN ('bom', 'toc')
              AND upper(pd.title) NOT LIKE '%AUFBAU%'
              AND upper(pd.title) NOT LIKE '%LEGENDE%'
              AND upper(pd.eplan_page_id) NOT LIKE '%/400%'
              AND upper(pd.eplan_page_id) NOT LIKE '%/401%'
              AND upper(pd.eplan_page_id) NOT LIKE '%/403%'
              AND upper(pd.eplan_page_id) NOT LIKE '%/404%'
              AND length(trim(l.src_label)) >= 2
            LIMIT 12
            """,
            top_src,
        ).fetchall()
        # Deduplica por (src_page, dst_page) para evitar repetir a mesma folha 3x
        seen_links: Set[Tuple[int, int]] = set()
        for r in l_rows:
            pair = (r["src_page"], r["dst_page"])
            if pair not in seen_links:
                seen_links.add(pair)
                cross_links.append(dict(r))

    # Extrai trecho textual limpo das principais páginas EPLAN para contexto rico
    eplan_page_snippets: List[Dict] = []
    for ph in eplan_pages_hits[:8]:
        txt_row = conn.execute(
            "SELECT full_text FROM eplan_pages WHERE pdf_page = ?", (ph["pdf_page"],)
        ).fetchone()
        snippet = (txt_row["full_text"][:1100] if txt_row and txt_row["full_text"] else "")
        eplan_page_snippets.append({**ph, "snippet": snippet})

    # -------------------------------------------------------------------------
    # 3. BUSCA NOS MANUAIS OEM (BM25 / FTS5 Multilíngue)
    # -------------------------------------------------------------------------
    oem_hits: List[Dict] = []
    fts_oem = _sanitize_fts_tokens(
        signals["tags"] + signals["drive_codes"] + signals["de_terms"] + signals["en_terms"] + [query_pt],
        max_tokens=12,
    )
    if fts_oem:
        try:
            # Se o glossário apontou manuais OEM específicos, prioriza esses manuais primeiro
            if signals["target_manuals"]:
                m_ph = ",".join("?" for _ in signals["target_manuals"])
                rows = conn.execute(
                    f"""
                    SELECT c.source_doc, c.subsystem, c.language, c.manual_title_pt,
                           c.pdf_page, c.section_title, c.content
                    FROM oem_chunks_fts f
                    JOIN oem_chunks c ON c.id = f.rowid
                    WHERE oem_chunks_fts MATCH ?
                      AND c.source_doc IN ({m_ph})
                    ORDER BY bm25(oem_chunks_fts)
                    LIMIT 4
                    """,
                    [fts_oem, *signals["target_manuals"]],
                ).fetchall()
                oem_hits.extend([dict(r) for r in rows])

            if len(oem_hits) < 4:
                rows = conn.execute(
                    """
                    SELECT c.source_doc, c.subsystem, c.language, c.manual_title_pt,
                           c.pdf_page, c.section_title, c.content
                    FROM oem_chunks_fts f
                    JOIN oem_chunks c ON c.id = f.rowid
                    WHERE oem_chunks_fts MATCH ?
                    ORDER BY bm25(oem_chunks_fts)
                    LIMIT 5
                    """,
                    (fts_oem,),
                ).fetchall()
                seen_oem = {(x["source_doc"], x["pdf_page"]) for x in oem_hits}
                for r in rows:
                    if (r["source_doc"], r["pdf_page"]) not in seen_oem:
                        oem_hits.append(dict(r))
                        seen_oem.add((r["source_doc"], r["pdf_page"]))
                        if len(oem_hits) >= 5:
                            break
        except sqlite3.OperationalError:
            pass

    # -------------------------------------------------------------------------
    # 3b. HISTÓRICO DE ORDENS DE SERVIÇO (work_orders_fts)
    # -------------------------------------------------------------------------
    work_order_hits: List[Dict] = []
    try:
        has_wo = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='work_orders'"
        ).fetchone()
        if has_wo:
            pt_words = re.findall(r"[a-zA-ZÀ-ÿ0-9]{3,}", query_pt)
            wo_tokens = list(dict.fromkeys(pt_words + signals["dx_codes"] + signals["drive_codes"] + signals["tags"]))
            fts_wo = _sanitize_fts_tokens(wo_tokens, max_tokens=10)
            if fts_wo:
                rows = conn.execute(
                    """
                    SELECT w.occurred_at, w.description, w.breakdown_min, w.subsystem,
                           w.eplan_refs, w.mapping_status, COALESCE(w.solution, '') AS solution
                    FROM work_orders_fts f
                    JOIN work_orders w ON w.id = f.rowid
                    WHERE work_orders_fts MATCH ?
                    ORDER BY CASE WHEN COALESCE(w.solution, '') != '' THEN 0 ELSE 1 END,
                             bm25(work_orders_fts), w.breakdown_min DESC
                    LIMIT 6
                    """,
                    (fts_wo,),
                ).fetchall()
                work_order_hits.extend([dict(r) for r in rows])

            # Busca direta para padrões como DF575 / DF 575 / DF 480
            if not work_order_hits:
                df_m = re.search(r"\bDF\s*[-:]?\s*(\d+)\b", query_pt, re.I)
                if df_m:
                    num = df_m.group(1)
                    rows = conn.execute(
                        """
                        SELECT occurred_at, description, breakdown_min, subsystem,
                               eplan_refs, mapping_status, COALESCE(solution, '') AS solution
                        FROM work_orders
                        WHERE upper(description) LIKE ?
                        ORDER BY CASE WHEN COALESCE(solution, '') != '' THEN 0 ELSE 1 END,
                                 breakdown_min DESC
                        LIMIT 6
                        """,
                        (f"%{num}%",),
                    ).fetchall()
                    work_order_hits.extend([dict(r) for r in rows])
    except sqlite3.OperationalError:
        pass

    t_db = time.perf_counter()

    # -------------------------------------------------------------------------
    # 4. RECORTE VISUAL CIRÚRGICO EM 300 DPI (Sob demanda, < 150 ms por recorte)
    # -------------------------------------------------------------------------
    crops: List[Dict] = []
    if generate_crops and max_crops > 0 and EPLAN_MASTER_PDF.exists():
        used_pages: Set[int] = set()

        # Prioridade 1: página principal encontrada com busca de tag/termo ou link highlight exato
        # Se houver uma tag explícita nos links cruzados, prioriza esse link!
        prioritized_links = []
        for lk in cross_links:
            lbl_u = (lk["src_label"] or "").upper()
            score = 0
            if any(t in lbl_u for t in signals["tags"]):
                score += 10
            if any(a in lbl_u for a in signals["io_addrs"]):
                score += 8
            if lk["dst_type"] in ("electrical", "pneumatic", "robot"):
                score += 3
            prioritized_links.append((score, lk))
        prioritized_links.sort(key=lambda x: x[0], reverse=True)

        # Primeiro recorte: página esquemática principal (elétrica/pneumática/robô/geral)
        for ph in eplan_page_snippets:
            if len(crops) >= max_crops:
                break
            if ph["page_type"] in ("bom", "toc"):
                continue
            pno = ph["pdf_page"]
            if pno in used_pages:
                continue
            # Prioriza busca direta por tag/I/O/termo na folha antes de cair em link genérico
            kw_search = signals["tags"] + signals["io_addrs"] + signals["de_terms"][:3]
            bbox = _find_tag_bbox_on_page(pno, kw_search)
            focus_label = ph["title"]
            if bbox is None:
                for _sc, lk in prioritized_links:
                    if lk["src_page"] == pno:
                        bbox = (lk["src_x0"], lk["src_y0"], lk["src_x1"], lk["src_y1"])
                        focus_label = lk["src_label"]
                        break
            fname = CROPS_DIR / f"full_p{pno}_{int(time.time()*1000)%100000}.png"
            out_png = render_eplan_full_page(pdf_page=pno, bbox=bbox, output_path=fname, dpi=180)
            crops.append(
                {
                    "image_path": str(out_png),
                    "source_doc": EPLAN_MASTER_PDF.name,
                    "pdf_page": pno,
                    "eplan_page_id": ph["eplan_page_id"],
                    "title": ph["title"],
                    "focus_label": focus_label,
                    "reason": "Folha esquemática completa (com destaque no ponto encontrado)",
                }
            )
            used_pages.add(pno)
            break

        # Segundo recorte: destino de referência cruzada com zoom 300 DPI ampliado
        for _sc, lk in prioritized_links:
            if len(crops) >= max_crops:
                break
            dst_p = lk["dst_page"]
            if dst_p in used_pages or lk["dst_x0"] is None:
                continue
            fname = CROPS_DIR / f"crop_xref_p{dst_p}_{int(time.time()*1000)%100000}.png"
            out_png = render_eplan_crop(
                pdf_page=dst_p,
                bbox=(lk["dst_x0"], lk["dst_y0"], lk["dst_x1"], lk["dst_y1"]),
                output_path=fname,
                padding_pt=240.0,
                dpi=300,
            )
            crops.append(
                {
                    "image_path": str(out_png),
                    "source_doc": EPLAN_MASTER_PDF.name,
                    "pdf_page": dst_p,
                    "eplan_page_id": lk["dst_id"],
                    "title": lk["dst_title"],
                    "focus_label": lk["src_label"],
                    "reason": f"Referência cruzada automática vinda de {lk['src_id']} (PDF p.{lk['src_page']})",
                }
            )
            used_pages.add(dst_p)

    t_end = time.perf_counter()

    # Lista de tags/páginas verificadas para guardrail de zero alucinação
    verified_pages = [
        f"{p['eplan_page_id']} (14-01E422737.pdf, p.{p['pdf_page']})" for p in eplan_page_snippets
    ]
    verified_tags = sorted(
        {
            *(d["full_tag"] for d in eplan_devices),
            *(i["io_address"] for i in eplan_io if i.get("io_address")),
            *(i["device_pin"] for i in eplan_io if i.get("device_pin")),
            *(b["bmk"] for b in eplan_bom if b.get("bmk")),
        }
    )[:30]

    return {
        "query_pt": query_pt,
        "signals": signals,
        "dx200_alarms": dx_hits[:5],
        "drive_plc_faults": drive_hits[:4],
        "eplan_pages": eplan_page_snippets,
        "eplan_devices": eplan_devices[:10],
        "eplan_plc_io": eplan_io[:15],
        "eplan_terminals": eplan_terminals[:8],
        "eplan_bom": eplan_bom[:8],
        "eplan_cross_links": cross_links[:10],
        "oem_manuals": oem_hits[:5],
        "work_orders": work_order_hits[:6],
        "crops": crops,
        "verified_pages": verified_pages,
        "verified_tags": verified_tags,
        "timing_ms": {
            "db_search_ms": round((t_db - t_start) * 1000, 1),
            "crop_render_ms": round((t_end - t_db) * 1000, 1),
            "total_retrieval_ms": round((t_end - t_start) * 1000, 1),
        },
    }
