"""Teste ponta a ponta dos 6 cenários reais de diagnóstico (latência, precisão, rastreabilidade e recortes 300 DPI)."""

from pathlib import Path
from src.agent import stream_diagnosis

SCENARIOS = [
    "O transportador para ao fim de 5 segundos e aparece o erro F023",
    "O robô 1 parou com alarme 0116 no controlador DX200",
    "O servodrive da mesa giratória do gravador 1 travou com erro F08",
    "O sensor =SS5-190BD1V do gravador 1 não confirma peça fixada",
    "A porta de segurança T1 Euchner MGB não libera e indica falha em E2.1",
    "O climatizador do painel elétrico SS2 mostrou erro A2 no display",
]

print("=" * 72)
print("TESTE PONTA A PONTA — ASSISTENTE DE MANUTENÇÃO RC1-50P-16001")
print("=" * 72)

for idx, q in enumerate(SCENARIOS, 1):
    bundle, gen = stream_diagnosis(query_pt=q, history=[], provider="offline", max_crops=2)
    resp = "".join(gen)
    tm = bundle["timing_ms"]
    crops_ok = [Path(c["image_path"]).exists() for c in bundle["crops"]]
    print(f"\n[{idx}] Pergunta: {q}")
    print(f"    Latência: DB={tm['db_search_ms']} ms | Crop 300 DPI={tm['crop_render_ms']} ms | Total={tm['total_retrieval_ms']} ms")
    print(f"    DX200={len(bundle['dx200_alarms'])} | Drive/CLP={len(bundle['drive_plc_faults'])} | EPLAN págs={len(bundle['eplan_pages'])} | I/O={len(bundle['eplan_plc_io'])} | Links={len(bundle['eplan_cross_links'])} | Manuais OEM={len(bundle['oem_manuals'])}")
    print(f"    Recortes 300 DPI ({len(bundle['crops'])}, existem={crops_ok}): {[(c['eplan_page_id'], c['pdf_page']) for c in bundle['crops']]}")
    # Verifica presença das 5 secções obrigatórias em Português
    required = [
        "### 1. Diagnóstico",
        "### 2. Guia Prático",
        "### 3. Contexto Técnico",
        "### 4. Rastreabilidade Obrigatória",
        "### 5. Próxima Pergunta",
    ]
    missing = [r for r in required if r not in resp]
    print(f"    Secções obrigatórias OK: {len(missing) == 0} (faltando={missing})")
    if idx == 1:
        print("\n--- AMOSTRA DE RESPOSTA COMPLETA (CENÁRIO 1: F023) ---")
        print(resp[:1400])
        print("--- FIM DA AMOSTRA ---")
