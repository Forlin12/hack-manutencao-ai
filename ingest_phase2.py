"""Ingestão Complementar (Fase 2): Manuais OEM + Catálogo CLP/Inversores (SEW MDX61B, Siemens S7/3RM1, Rittal A1..A19).

Adiciona de forma incremental ao `data/maintenance.db` sem reprocessar o EPLAN de 1.312 páginas:
1. `drive_plc_faults` + FTS5 (SEW MOVIDRIVE MDX61B, Siemens 3RM1, Siemens S7-300/1512SP, Rittal A1..A19)
2. `oem_chunks` + FTS5 (todos os 6 manuais OEM em `Manuais/Manuais/`, incluindo RC1-50P com PyMuPDF resiliente a zlib)
3. Entradas adicionais no `glossary` para SEW MDX61B, Siemens 3RM1 e CLPs Siemens.
"""

from __future__ import annotations

import re
import sqlite3
import time
from pathlib import Path
from typing import Dict, List, Tuple

import pymupdf

from src.config import DB_PATH, OEM_MANUALS
from src.plc_drive_catalog import DRIVE_PLC_FAULTS, RITTAL_ALG16_FAULTS


MANUAL_SUBSYSTEM_MAP = {
    "rc1_50p_en": ("rc1_50p", "EN", "Manual Geral da Máquina RC1-50P-16001"),
    "borries": ("borries", "DE", "Manual Gravador/Marcador Borries SOB-LDM20.0"),
    "euchner_mgb": ("euchner_mgb", "DE", "Manual Chave de Porta de Segurança Euchner MGB"),
    "flintec_ft10": ("flintec_ft10", "DE", "Manual Indicador de Força/Balança Flintec FT-10"),
    "microhawk_id40": ("microhawk_id40", "EN", "Manual Scanner MicroHAWK ID-40"),
    "rittal_sk": ("rittal_sk", "DE", "Manual Climatizador de Painel Rittal SK"),
}

EXTRA_GLOSSARY = [
    (
        "acionamento",
        "inversor / servodrive / SEW / MOVIDRIVE / MDX61B",
        "inversor de frequencia, drive, servorregulador, erro F01, erro F08, erro F14, erro F28, erro F42, display U",
        "Servoregler, MOVIDRIVE, MDX61B, Antrieb, Regler, Sicherer Halt, Motorbremse, BMV5",
        "servo drive, inverter, SEW, MOVIDRIVE, MDX61B, STO, brake",
        "=SS2/20..31,=SS3/20..51,=SS5/20..71,=ZUF/50,=SS3/3.a,=SS5/3.a,=ALG/17,=ALG/17.a",
        "Referência Técnica SEW MOVIDRIVE MDX61B",
        "Servodrives SEW MOVIDRIVE MDX61B0055/0110 PROFINET usados em todos os eixos servo da máquina.",
    ),
    (
        "acionamento",
        "partida de motor / esteira / transportador / 3RM1",
        "motorstarter, partida direta, partida reversora, esteira para, transportador para, sobrecarga esteira, erro F023, relé 95-96",
        "Motorstarter, 3RM1, Direktstarter, Wendestarter, Baender, Austragbaender, Rohrzufuhr, Mattenzufuhr, Monozufuhr, Motorschutzkontrolle",
        "motor starter, conveyor, belt, 3RM1, overload, direct starter",
        "=ALG/80,=ALG/81,=SS2/8,=SS2/80,=SS5/8,=SS5/80,=ZUF/8,=ZUF/80,=ZUF/85,=ZUF/87,=ZUF/88",
        "14-01E422737.pdf (=ALG/80-81)",
        "Partidas híbridas Siemens SIRIUS 3RM1 (0,4-2,0A) controlam as esteiras/transportadores da máquina; contato de falha 95-96/95-98.",
    ),
    (
        "clp_rede",
        "CLP Siemens / CPU 317 / CPU 1512SP / LED SF / LED BF",
        "plc siemens, cpu em stop, led vermelho clp, bus fault, system fault, failsafe, passivação, pc 827d, ihm",
        "CPU 317-2 PN/DP, CPU 1512SP F-1 PN, SPS, PROFINET, ET 200, ET 200SP, PC 827D, Baugruppe",
        "Siemens PLC, S7-300, ET 200SP, failsafe, PROFINET, bus fault, system fault",
        "=SS1/70,=UESI/1..103,=SS1/3,=SS1/4.a",
        "Referência Técnica Siemens S7-300 / ET 200SP",
        "CLPs principais da linha: Siemens CPU 317-2 PN/DP (quadro SS1) e CPU 1512SP F-1 PN (Failsafe), mais IPC PC 827D.",
    ),
]


def ensure_phase2_tables(conn: sqlite3.Connection) -> None:
    conn.executescript(
        """
        DROP TABLE IF EXISTS drive_plc_faults;
        DROP TABLE IF EXISTS drive_plc_faults_fts;
        DROP TABLE IF EXISTS oem_chunks;
        DROP TABLE IF EXISTS oem_chunks_fts;

        -- Tabela unificada de falhas CLP / Servodrives / Motorstarters / Climatizador (=ALG/16)
        CREATE TABLE drive_plc_faults (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            equipment TEXT NOT NULL,
            domain TEXT NOT NULL,
            code TEXT NOT NULL,
            aliases TEXT,
            title_pt TEXT NOT NULL,
            description_pt TEXT,
            remedy_pt TEXT,
            eplan_pages TEXT,
            source_doc TEXT,
            source_section TEXT
        );
        CREATE INDEX idx_dpf_code ON drive_plc_faults(code);
        CREATE INDEX idx_dpf_domain ON drive_plc_faults(domain);

        CREATE VIRTUAL TABLE drive_plc_faults_fts USING fts5(
            equipment,
            code,
            aliases,
            title_pt,
            description_pt,
            remedy_pt,
            eplan_pages,
            content='drive_plc_faults',
            content_rowid='id',
            tokenize='unicode61 remove_diacritics 2'
        );

        -- Chunks estruturados dos manuais OEM com rastreabilidade exata (arquivo, página, seção)
        CREATE TABLE oem_chunks (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            source_doc TEXT NOT NULL,
            subsystem TEXT NOT NULL,
            language TEXT NOT NULL,
            manual_title_pt TEXT NOT NULL,
            pdf_page INTEGER NOT NULL,
            section_title TEXT,
            content TEXT NOT NULL
        );
        CREATE INDEX idx_oem_subsystem ON oem_chunks(subsystem);
        CREATE INDEX idx_oem_doc_page ON oem_chunks(source_doc, pdf_page);

        CREATE VIRTUAL TABLE oem_chunks_fts USING fts5(
            source_doc,
            subsystem,
            section_title,
            content,
            content='oem_chunks',
            content_rowid='id',
            tokenize='unicode61 remove_diacritics 2'
        );
        """
    )


def clean_manual_text(raw: str) -> str:
    """Limpa espaços duplicados e artefatos leves de extração mantendo códigos técnicos intactos."""
    lines = []
    for ln in raw.splitlines():
        s = re.sub(r"[ \t]+", " ", ln).strip()
        if not s:
            continue
        # Remove artefatos comuns de idioma do Word em Flintec ('en-US en-GB ...')
        if re.fullmatch(r"(?:en-US|en-GB|de-DE|\s)+", s):
            continue
        lines.append(s)
    return "\n".join(lines)


def build_page_section_map(doc: pymupdf.Document) -> Dict[int, str]:
    """Mapeia cada página PDF (1-based) para o título da seção/capítulo mais recente dos bookmarks."""
    toc = doc.get_toc()
    if not toc:
        return {}
    toc_sorted = sorted([(pno, title.strip()) for _lvl, title, pno in toc if pno > 0], key=lambda x: x[0])
    page_sec: Dict[int, str] = {}
    cur_sec = ""
    idx = 0
    for p in range(1, len(doc) + 1):
        while idx < len(toc_sorted) and toc_sorted[idx][0] <= p:
            cur_sec = toc_sorted[idx][1]
            idx += 1
        page_sec[p] = cur_sec
    return page_sec


def chunk_text(text: str, max_chars: int = 1600, overlap: int = 200) -> List[str]:
    """Divide texto longo de página em blocos coesos preservando quebras de linha."""
    if len(text) <= max_chars:
        return [text]
    chunks = []
    start = 0
    n = len(text)
    while start < n:
        end = min(n, start + max_chars)
        if end < n:
            nl = text.rfind("\n", start + max_chars // 2, end)
            if nl != -1:
                end = nl
        chunks.append(text[start:end].strip())
        if end >= n:
            break
        start = max(end - overlap, start + 1)
    return [c for c in chunks if len(c) >= 30]


def ingest_drive_plc_faults(conn: sqlite3.Connection) -> int:
    rows = []
    for item in DRIVE_PLC_FAULTS:
        rows.append(
            (
                item["equipment"],
                item["domain"],
                item["code"],
                item["aliases"],
                item["title_pt"],
                item["description_pt"],
                item["remedy_pt"],
                item["eplan_pages"],
                item["source_doc"],
                item["source_section"],
            )
        )
    for code, title_pt, remedy_pt in RITTAL_ALG16_FAULTS:
        rows.append(
            (
                "Rittal SK Climatizador (e-Comfortcontroller)",
                "cooling",
                code,
                f"RITTAL,KLIMAGERAET,CLIMATIZADOR,AR CONDICIONADO,{code}",
                title_pt,
                f"Código de falha {code} exibido no display do climatizador de painel Rittal SK (listado na folha EPLAN =ALG/16).",
                remedy_pt,
                "=ALG/16,=SS1/2,=SS2/2,=SS3/2,=SS5/2",
                "14-01E422737.pdf (=ALG/16 p.116) + Rittal Dachklima DE.pdf",
                f"=ALG/16 — Código Display {code}",
            )
        )

    cur = conn.cursor()
    cur.executemany(
        """INSERT INTO drive_plc_faults(
            equipment, domain, code, aliases, title_pt, description_pt, remedy_pt,
            eplan_pages, source_doc, source_section
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        rows,
    )
    cur.execute("INSERT INTO drive_plc_faults_fts(drive_plc_faults_fts) VALUES ('rebuild');")
    conn.commit()
    return len(rows)


def ingest_oem_manuals(conn: sqlite3.Connection) -> Dict[str, int]:
    """Ingere todos os manuais OEM relevantes (evitando duplicata pt-PT mal traduzida)."""
    stats: Dict[str, int] = {}
    all_rows: List[Tuple] = []

    for key, (subsystem, lang, title_pt) in MANUAL_SUBSYSTEM_MAP.items():
        pdf_path: Path = OEM_MANUALS[key]
        if not pdf_path.exists():
            print(f"[AVISO] Manual não encontrado: {pdf_path}")
            continue
        doc = pymupdf.open(pdf_path)
        sec_map = build_page_section_map(doc)
        doc_chunks = 0

        for p_idx in range(len(doc)):
            pdf_page = p_idx + 1
            cleaned = clean_manual_text(doc[p_idx].get_text("text"))
            if len(cleaned) < 25:
                continue
            section = sec_map.get(pdf_page, "")
            for piece in chunk_text(cleaned):
                all_rows.append(
                    (pdf_path.name, subsystem, lang, title_pt, pdf_page, section, piece)
                )
                doc_chunks += 1

        doc.close()
        stats[pdf_path.name] = doc_chunks
        print(f"  [Manual OEM] {pdf_path.name:40s} ({lang}) -> {doc_chunks} chunks indexados")

    cur = conn.cursor()
    cur.executemany(
        """INSERT INTO oem_chunks(
            source_doc, subsystem, language, manual_title_pt, pdf_page, section_title, content
        ) VALUES (?, ?, ?, ?, ?, ?, ?)""",
        all_rows,
    )
    cur.execute("INSERT INTO oem_chunks_fts(oem_chunks_fts) VALUES ('rebuild');")
    conn.commit()
    return stats


def update_glossary(conn: sqlite3.Connection) -> int:
    cur = conn.cursor()
    existing = {r[0] for r in cur.execute("SELECT termo_pt FROM glossary").fetchall()}
    to_add = [row for row in EXTRA_GLOSSARY if row[1] not in existing]
    if to_add:
        cur.executemany(
            """INSERT INTO glossary(
                categoria, termo_pt, sinonimos_pt, termos_de, termos_en, prefixos_eplan, manual_oem, notas_pt
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            to_add,
        )
        cur.execute("INSERT INTO glossary_fts(glossary_fts) VALUES ('rebuild');")
        conn.commit()
    return cur.execute("SELECT count(*) FROM glossary").fetchone()[0]


def main() -> None:
    t0 = time.time()
    conn = sqlite3.connect(str(DB_PATH))
    ensure_phase2_tables(conn)

    dpf_count = ingest_drive_plc_faults(conn)
    print(f"[CLP/Inversores/Rittal] {dpf_count} falhas estruturadas indexadas em drive_plc_faults.")

    manual_stats = ingest_oem_manuals(conn)
    glossary_total = update_glossary(conn)

    conn.execute(
        "INSERT OR REPLACE INTO metadata VALUES ('phase2_completed', 'true')"
    )
    conn.commit()
    conn.close()

    total_chunks = sum(manual_stats.values())
    db_mb = DB_PATH.stat().st_size / (1024 * 1024)
    print("\n" + "=" * 68)
    print("INGESTÃO FASE 2 CONCLUÍDA COM SUCESSO")
    print("=" * 68)
    print(f"Banco SQLite atualizado: {DB_PATH} ({db_mb:.2f} MB) | Tempo: {time.time() - t0:.1f}s")
    print(f"Falhas CLP/Inversores/Rittal: {dpf_count} registros estruturados (SEW MDX61B, Siemens S7/3RM1, Rittal A1..A19)")
    print(f"Manuais OEM indexados:        {len(manual_stats)} arquivos -> {total_chunks} chunks com FTS5")
    print(f"Glossário De-Para total:      {glossary_total} mapeamentos PT <-> DE <-> EN")


if __name__ == "__main__":
    main()
