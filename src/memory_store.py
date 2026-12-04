"""Memória de Casos Resolvidos (Auto-realimentação com 0 tokens) — RC1-50P-16001.

Armazena no próprio `data/maintenance.db` (tabelas `resolved_cases` + `resolved_cases_fts`)
os diagnósticos validados pelos operadores/técnicos no chão de fábrica.
Quando uma pergunta equivalente voltar a ocorrer, responde direto do SQLite (~10 ms, 0 tokens).
"""

from __future__ import annotations

from contextlib import closing
from datetime import datetime
import hashlib
from pathlib import Path
import re
import sqlite3
import unicodedata
from typing import Any, Dict, List, Optional, Set

from src.config import DATA_DIR, DB_PATH

MEMORY_IMAGES_DIR = DATA_DIR / "memory_images"

STOPWORDS_PT = {
    "a", "o", "as", "os", "de", "da", "do", "das", "dos", "em", "na", "no", "nas", "nos",
    "um", "uma", "uns", "umas", "e", "ou", "que", "com", "por", "para", "se", "ao", "aos",
    "esta", "estao", "estar", "foi", "ser", "tem", "nao", "mais", "muito", "como", "qual",
    "quais", "onde", "quando", "porque", "me", "meu", "minha", "aqui", "ali", "isso", "esse",
    "essa", "este", "maquina", "linha", "erro", "problema", "falha", "alarme",
}


def _normalize_text(text: str) -> str:
    s = unicodedata.normalize("NFKD", text or "")
    s = "".join(ch for ch in s if not unicodedata.combining(ch))
    s = re.sub(r"[^a-zA-Z0-9]+", " ", s.lower()).strip()
    return re.sub(r"\s+", " ", s)


def _key_tokens(text: str) -> Set[str]:
    norm = _normalize_text(text)
    toks = {t for t in norm.split() if len(t) >= 2 and t not in STOPWORDS_PT}
    return toks


def ensure_memory_table(db_path: Path = DB_PATH) -> None:
    """Garante a existência das tabelas `resolved_cases` e `resolved_cases_fts`."""
    if not db_path.exists():
        return
    with closing(sqlite3.connect(str(db_path), timeout=10.0)) as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS resolved_cases (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                question TEXT NOT NULL,
                question_norm TEXT NOT NULL,
                answer TEXT NOT NULL,
                root_cause TEXT DEFAULT '',
                image_path TEXT DEFAULT '',
                hit_count INTEGER DEFAULT 1,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """
        )
        # Migração segura para bancos já existentes sem as colunas image_path / image_hash
        cols = {r[1] for r in conn.execute("PRAGMA table_info(resolved_cases)")}
        if "image_path" not in cols:
            conn.execute("ALTER TABLE resolved_cases ADD COLUMN image_path TEXT DEFAULT ''")
        if "image_hash" not in cols:
            conn.execute("ALTER TABLE resolved_cases ADD COLUMN image_hash TEXT DEFAULT ''")
        conn.execute(
            """
            CREATE VIRTUAL TABLE IF NOT EXISTS resolved_cases_fts USING fts5(
                question,
                root_cause,
                answer,
                content='resolved_cases',
                content_rowid='id',
                tokenize='unicode61 remove_diacritics 2'
            )
            """
        )
        conn.commit()


def save_resolved_case(
    question: str,
    answer: str,
    root_cause: str = "",
    image_bytes: Optional[bytes] = None,
    image_ext: str = ".png",
    db_path: Path = DB_PATH,
) -> int:
    """Salva (ou atualiza) um caso resolvido na memória do SQLite, com foto opcional."""
    ensure_memory_table(db_path)
    q_clean = (question or "").strip()
    q_norm = _normalize_text(q_clean)
    now = datetime.now().strftime("%d/%m/%Y %H:%M")

    saved_img_path = ""
    saved_img_hash = ""
    if image_bytes:
        saved_img_hash = hashlib.sha256(image_bytes).hexdigest()
        MEMORY_IMAGES_DIR.mkdir(parents=True, exist_ok=True)
        ext = image_ext if image_ext.startswith(".") else f".{image_ext}"
        if ext.lower() not in (".png", ".jpg", ".jpeg", ".webp"):
            ext = ".png"
        fname = f"case_{datetime.now().strftime('%Y%m%d_%H%M%S_%f')}{ext.lower()}"
        out_img = MEMORY_IMAGES_DIR / fname
        out_img.write_bytes(image_bytes)
        saved_img_path = str(out_img)

    with closing(sqlite3.connect(str(db_path), timeout=10.0)) as conn:
        existing = conn.execute(
            "SELECT id, hit_count FROM resolved_cases WHERE question_norm = ?",
            (q_norm,),
        ).fetchone()
        if existing:
            case_id = existing[0]
            conn.execute(
                """
                UPDATE resolved_cases
                SET answer = ?,
                    root_cause = CASE WHEN ? != '' THEN ? ELSE root_cause END,
                    image_path = CASE WHEN ? != '' THEN ? ELSE image_path END,
                    image_hash = CASE WHEN ? != '' THEN ? ELSE image_hash END,
                    hit_count = hit_count + 1,
                    updated_at = ?
                WHERE id = ?
                """,
                (
                    answer.strip(),
                    root_cause.strip(),
                    root_cause.strip(),
                    saved_img_path,
                    saved_img_path,
                    saved_img_hash,
                    saved_img_hash,
                    now,
                    case_id,
                ),
            )
        else:
            cur = conn.execute(
                """
                INSERT INTO resolved_cases
                    (question, question_norm, answer, root_cause, image_path, image_hash, hit_count, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, 1, ?, ?)
                """,
                (q_clean, q_norm, answer.strip(), root_cause.strip(), saved_img_path, saved_img_hash, now, now),
            )
            case_id = int(cur.lastrowid)

        conn.execute("INSERT INTO resolved_cases_fts(resolved_cases_fts) VALUES('rebuild')")
        conn.commit()
    return case_id


def find_resolved_case_by_image(image_bytes: bytes, db_path: Path = DB_PATH) -> Optional[Dict[str, Any]]:
    """Reconhece instantaneamente (0 tokens) uma imagem já cadastrada em `resolved_cases` pelo hash SHA-256."""
    if not image_bytes or not db_path.exists():
        return None
    ensure_memory_table(db_path)
    img_hash = hashlib.sha256(image_bytes).hexdigest()
    with closing(sqlite3.connect(str(db_path), timeout=10.0)) as conn:
        conn.row_factory = sqlite3.Row
        row = conn.execute(
            "SELECT * FROM resolved_cases WHERE image_hash = ? LIMIT 1",
            (img_hash,),
        ).fetchone()
        if row:
            conn.execute(
                "UPDATE resolved_cases SET hit_count = hit_count + 1 WHERE id = ?",
                (row["id"],),
            )
            conn.commit()
            res = dict(row)
            res["hit_count"] = int(res.get("hit_count", 1)) + 1
            res["match_score"] = 1.0
            return res
    return None


def find_resolved_case(query_pt: str, db_path: Path = DB_PATH) -> Optional[Dict[str, Any]]:
    """Procura um caso já validado com alta confiança (evita falsos positivos)."""
    if not db_path.exists():
        return None
    ensure_memory_table(db_path)

    q_norm = _normalize_text(query_pt)
    if len(q_norm) < 3:
        return None

    with closing(sqlite3.connect(str(db_path), timeout=10.0)) as conn:
        conn.row_factory = sqlite3.Row

        # 1. Match exato normalizado (100% de confiança)
        row = conn.execute(
            "SELECT * FROM resolved_cases WHERE question_norm = ? LIMIT 1",
            (q_norm,),
        ).fetchone()
        if row:
            conn.execute(
                "UPDATE resolved_cases SET hit_count = hit_count + 1 WHERE id = ?",
                (row["id"],),
            )
            conn.commit()
            res = dict(row)
            res["hit_count"] = int(res.get("hit_count", 1)) + 1
            res["match_score"] = 1.0
            return res

        # 2. Match FTS5 + verificação estrita de sobreposição de tokens-chave (Jaccard >= 0.65)
        q_toks = _key_tokens(query_pt)
        if not q_toks:
            return None

        fts_expr = " OR ".join(f'"{t}"' for t in list(q_toks)[:10])
        try:
            candidates = conn.execute(
                """
                SELECT c.*
                FROM resolved_cases_fts f
                JOIN resolved_cases c ON c.id = f.rowid
                WHERE resolved_cases_fts MATCH ?
                ORDER BY bm25(resolved_cases_fts)
                LIMIT 5
                """,
                (fts_expr,),
            ).fetchall()
        except sqlite3.OperationalError:
            candidates = []

        best_row = None
        best_score = 0.0
        for cand in candidates:
            c_toks = _key_tokens(cand["question"])
            if not c_toks:
                continue
            inter = len(q_toks & c_toks)
            union = len(q_toks | c_toks)
            jaccard = inter / union if union else 0.0
            if jaccard > best_score:
                best_score = jaccard
                best_row = cand

        if best_row is not None and best_score >= 0.65:
            conn.execute(
                "UPDATE resolved_cases SET hit_count = hit_count + 1 WHERE id = ?",
                (best_row["id"],),
            )
            conn.commit()
            res = dict(best_row)
            res["hit_count"] = int(res.get("hit_count", 1)) + 1
            res["match_score"] = round(best_score, 2)
            return res

    return None


def count_resolved_cases(db_path: Path = DB_PATH) -> int:
    if not db_path.exists():
        return 0
    ensure_memory_table(db_path)
    with closing(sqlite3.connect(str(db_path), timeout=10.0)) as conn:
        return int(conn.execute("SELECT count(*) FROM resolved_cases").fetchone()[0])


def list_resolved_cases(limit: int = 50, db_path: Path = DB_PATH) -> List[Dict[str, Any]]:
    """Lista os casos salvos na memória validada (mais recentes primeiro)."""
    if not db_path.exists():
        return []
    ensure_memory_table(db_path)
    with closing(sqlite3.connect(str(db_path), timeout=10.0)) as conn:
        conn.row_factory = sqlite3.Row
        rows = conn.execute(
            "SELECT id, question, root_cause, COALESCE(image_path, '') AS image_path, hit_count, updated_at "
            "FROM resolved_cases ORDER BY id DESC LIMIT ?",
            (limit,),
        ).fetchall()
        return [dict(r) for r in rows]


def delete_resolved_case(case_id: int, db_path: Path = DB_PATH) -> None:
    """Remove um caso da memória validada e reconstrói o índice FTS5."""
    if not db_path.exists():
        return
    ensure_memory_table(db_path)
    with closing(sqlite3.connect(str(db_path), timeout=10.0)) as conn:
        row = conn.execute(
            "SELECT COALESCE(image_path, '') FROM resolved_cases WHERE id = ?",
            (int(case_id),),
        ).fetchone()
        if row and row[0]:
            img_f = Path(row[0])
            if img_f.exists():
                try:
                    img_f.unlink()
                except OSError:
                    pass
        conn.execute("DELETE FROM resolved_cases WHERE id = ?", (int(case_id),))
        conn.execute("INSERT INTO resolved_cases_fts(resolved_cases_fts) VALUES('rebuild')")
        conn.commit()


def update_resolved_root_cause(case_id: int, root_cause: str, db_path: Path = DB_PATH) -> None:
    """Atualiza a causa raiz de um caso salvo e reconstrói o índice FTS5."""
    if not db_path.exists():
        return
    ensure_memory_table(db_path)
    now = datetime.now().strftime("%d/%m/%Y %H:%M")
    with closing(sqlite3.connect(str(db_path), timeout=10.0)) as conn:
        conn.execute(
            "UPDATE resolved_cases SET root_cause = ?, updated_at = ? WHERE id = ?",
            ((root_cause or "").strip(), now, int(case_id)),
        )
        conn.execute("INSERT INTO resolved_cases_fts(resolved_cases_fts) VALUES('rebuild')")
        conn.commit()
