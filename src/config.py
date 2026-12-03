"""Configurações centrais do Assistente de Manutenção Industrial (RC1-50P / 14-01E422737).

Suporta modo 100% portável: procura primeiro o PDF mestre em `./docs/14-01E422737.pdf`
dentro do próprio projeto e usa `HACK_SOURCE_DIR` como fallback.
"""

from pathlib import Path
import os

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = PROJECT_ROOT / "data"
DOCS_DIR = PROJECT_ROOT / "docs"
CROPS_DIR = PROJECT_ROOT / "crops"
DB_PATH = DATA_DIR / "maintenance.db"

# Diretório-fonte original (usado caso queira reexecutar a ingestão completa)
SOURCE_DIR = Path(os.getenv("HACK_SOURCE_DIR", r"C:\Users\Forlin\Downloads\hack"))

# Documento-mestre EPLAN (revisão 2022 — fonte única de verdade Elétrico + Pneumático)
_LOCAL_EPLAN = DOCS_DIR / "14-01E422737.pdf"
_SOURCE_EPLAN = SOURCE_DIR / "Esquemas" / "Esquemas" / "Electrico" / "14-01E422737.pdf"
EPLAN_MASTER_PDF = _LOCAL_EPLAN if _LOCAL_EPLAN.exists() else _SOURCE_EPLAN

EPLAN_LEGACY_2016_PDF = SOURCE_DIR / "Esquemas" / "Esquemas" / "EPLAN AND PNEUMATIC PLAN.pdf"

# Manuais e listas de alarmes (para re-ingestão opcional)
MANUALS_DIR = SOURCE_DIR / "Manuais" / "Manuais"
DX200_ALARM_PDF = MANUALS_DIR / "DX200_Alarm_List.pdf"

OEM_MANUALS = {
    "rc1_50p_en": MANUALS_DIR / "Dokumentation RC1-50P 16 001_en.pdf",
    "rc1_50p_pt": MANUALS_DIR / "Dokumentation RC1-50P 16 001_pt-PT.pdf",
    "borries": MANUALS_DIR / "Borries.pdf",
    "euchner_mgb": MANUALS_DIR / "Euchner Tuerschalter.pdf",
    "flintec_ft10": MANUALS_DIR / "Flintec Waage_Kraft.pdf",
    "microhawk_id40": MANUALS_DIR / "ID40 Scanner.pdf",
    "rittal_sk": MANUALS_DIR / "Rittal Dachklima DE.pdf",
}

# Regra obrigatória de idioma para a interface e respostas finais
ASSISTANT_LANGUAGE = "pt"
SYSTEM_LANGUAGE_RULE = (
    "Responda SEMPRE e EXCLUSIVAMENTE em Português. "
    "Traduza diagnósticos, descrições técnicas, procedimentos e perguntas interativas "
    "mesmo quando os documentos originais estiverem em Alemão ou Inglês. "
    "Preserve intactas apenas as tags de componentes, endereços de E/S, códigos de página EPLAN "
    "e códigos de alarme originais (ex.: =SS5-180BE0R, 10Y1, A180.0, =PN/10, 0116)."
)
