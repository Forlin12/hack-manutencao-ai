"""Rastreador de Tempo de Parada (MTTR) e Passagem de Turno — RC1-50P-16001.

Registra cada ocorrência atendida no chat (tempo decorrido desde a 1ª mensagem até
marcar como resolvido ou abrir uma nova conversa), compara com a média histórica
de `work_orders` e gera o relatório automático de Passagem de Turno.
"""

from __future__ import annotations

from contextlib import closing
from datetime import datetime
from pathlib import Path
import sqlite3
from typing import Any, Dict, List

from src.config import DB_PATH


def ensure_shift_table(db_path: Path = DB_PATH) -> None:
    if not db_path.exists():
        return
    with closing(sqlite3.connect(str(db_path), timeout=10.0)) as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS shift_incidents (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                started_at TEXT NOT NULL,
                ended_at TEXT NOT NULL,
                duration_sec INTEGER NOT NULL,
                symptom TEXT NOT NULL,
                level TEXT NOT NULL,
                status TEXT NOT NULL,
                root_cause TEXT DEFAULT '',
                historical_avg_min REAL DEFAULT 0.0
            )
            """
        )
        conn.commit()


def get_historical_avg_min(db_path: Path = DB_PATH) -> float:
    """Retorna a média histórica de parada (min) das OS com tempo registrado em `work_orders`."""
    if not db_path.exists():
        return 0.0
    with closing(sqlite3.connect(str(db_path), timeout=10.0)) as conn:
        has_wo = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='work_orders'"
        ).fetchone()
        if not has_wo:
            return 0.0
        row = conn.execute(
            "SELECT AVG(breakdown_min) FROM work_orders WHERE breakdown_min > 0"
        ).fetchone()
        return round(float(row[0]), 1) if row and row[0] else 0.0


def record_incident(
    started_ts: float,
    ended_ts: float,
    symptom: str,
    level: str = "Nível 1 (Operador)",
    status: str = "Encerrado",
    root_cause: str = "",
    db_path: Path = DB_PATH,
) -> int:
    """Grava uma parada encerrada em `shift_incidents`."""
    ensure_shift_table(db_path)
    dur_sec = max(1, int(round(ended_ts - started_ts)))
    started_str = datetime.fromtimestamp(started_ts).strftime("%d/%m/%Y %H:%M:%S")
    ended_str = datetime.fromtimestamp(ended_ts).strftime("%d/%m/%Y %H:%M:%S")
    hist_avg = get_historical_avg_min(db_path)

    with closing(sqlite3.connect(str(db_path), timeout=10.0)) as conn:
        cur = conn.execute(
            """
            INSERT INTO shift_incidents
                (started_at, ended_at, duration_sec, symptom, level, status, root_cause, historical_avg_min)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                started_str,
                ended_str,
                dur_sec,
                (symptom or "").strip()[:300],
                level,
                status,
                (root_cause or "").strip()[:300],
                hist_avg,
            ),
        )
        conn.commit()
        return int(cur.lastrowid)


def get_recent_incidents(limit: int = 30, db_path: Path = DB_PATH) -> List[Dict[str, Any]]:
    if not db_path.exists():
        return []
    ensure_shift_table(db_path)
    with closing(sqlite3.connect(str(db_path), timeout=10.0)) as conn:
        conn.row_factory = sqlite3.Row
        rows = conn.execute(
            "SELECT * FROM shift_incidents ORDER BY id DESC LIMIT ?",
            (limit,),
        ).fetchall()
        return [dict(r) for r in rows]


def format_duration(sec: int) -> str:
    m, s = divmod(max(0, int(sec)), 60)
    if m >= 60:
        h, m = divmod(m, 60)
        return f"{h}h {m:02d}m {s:02d}s"
    return f"{m}m {s:02d}s"


def build_shift_handover_report(incidents: List[Dict[str, Any]], hist_avg_min: float) -> str:
    """Gera texto estruturado de Passagem de Turno pronto para exportar/compartilhar."""
    now_str = datetime.now().strftime("%d/%m/%Y %H:%M")
    total = len(incidents)
    n1 = sum(1 for i in incidents if "Nível 1" in i.get("level", ""))
    n2 = sum(1 for i in incidents if "Nível 2" in i.get("level", ""))
    avg_sec = int(sum(i["duration_sec"] for i in incidents) / total) if total else 0
    avg_min = round(avg_sec / 60.0, 1)

    lines = [
        f"PASSAGEM DE TURNO — RC1-50P-16001 (FORVIA Faurecia)",
        f"Gerado em: {now_str}",
        "=" * 58,
        f"Total de atendimentos registrados: {total}",
        f"- Nível 1 (Operador): {n1}",
        f"- Nível 2 (Manutenção): {n2}",
        f"- MTTR médio no assistente: {format_duration(avg_sec)} ({avg_min} min)",
    ]
    if hist_avg_min > 0:
        lines.append(f"- Média histórica das OS (work_orders): {hist_avg_min} min")
    lines.append("")
    lines.append("DETALHAMENTO DAS PARADAS:")
    lines.append("-" * 58)
    for idx, inc in enumerate(incidents, 1):
        dur_str = format_duration(inc["duration_sec"])
        rc = f" | Ação/Causa: {inc['root_cause']}" if inc.get("root_cause") else ""
        lines.append(
            f"{idx}. [{inc['started_at']}] ({dur_str}) [{inc['level']} · {inc['status']}] "
            f"{inc['symptom']}{rc}"
        )
    return "\n".join(lines)


def get_top_critical_problems(limit: int = 6, db_path: Path = DB_PATH) -> Dict[str, Any]:
    """Retorna os maiores ofensores de tempo de parada (Pareto) a partir de `work_orders`."""
    if not db_path.exists():
        return {"by_subsystem": [], "top_events": []}
    with closing(sqlite3.connect(str(db_path), timeout=10.0)) as conn:
        conn.row_factory = sqlite3.Row
        has_wo = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='work_orders'"
        ).fetchone()
        if not has_wo:
            return {"by_subsystem": [], "top_events": []}

        sub_labels = {
            "pneumatica": "Ar / Pneumática",
            "embrulho_napa": "Embrulho / Napa",
            "borries_gravadora": "Gravadora Borries",
            "robo_dx200": "Robôs DX200",
            "empurrador_nio": "Empurrador NIO",
            "gbd_medidora": "Medidora GBD",
            "seguranca_energia": "Segurança / Energia",
            "alimentacao_tubo": "Alimentação Tubo",
            "robo_ou_ciclo_clp": "Ciclo / CLP",
            "nao_mapeado": "Outros / Sem alarme",
        }
        sub_rows = conn.execute(
            """
            SELECT subsystem, COUNT(*) AS qty, SUM(breakdown_min) AS total_min
            FROM work_orders
            WHERE breakdown_min > 0 AND subsystem NOT IN ('preventiva_ou_operacao', 'pmm_historico')
            GROUP BY subsystem
            ORDER BY total_min DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
        by_sub = [
            {
                "Subsistema": sub_labels.get(r["subsystem"], r["subsystem"]),
                "Horas": round((r["total_min"] or 0) / 60.0, 1),
                "Minutos": int(r["total_min"] or 0),
                "OS": int(r["qty"] or 0),
            }
            for r in sub_rows
        ]

        ev_rows = conn.execute(
            """
            SELECT occurred_at, description, breakdown_min
            FROM work_orders
            WHERE breakdown_min > 0 AND subsystem != 'preventiva_ou_operacao'
            ORDER BY breakdown_min DESC
            LIMIT 5
            """
        ).fetchall()
        top_ev = [dict(r) for r in ev_rows]
        return {"by_subsystem": by_sub, "top_events": top_ev}
