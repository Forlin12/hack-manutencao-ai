"""Suíte de Benchmark com 100 Perguntas Reais de Manutenção Industrial (RC1-50P-16001).

Avalia 10 categorias x 10 perguntas = 100 testes automatizados:
- Acurácia de recuperação contra gabarito esperado (alarmes, EPLAN, I/O, bornes, BOM, manuais OEM)
- Latência (média, p50, p95, máx) em SQLite/Grafo e renderização de recortes 300 DPI
- Conformidade com as 5 secções obrigatórias em Português e rastreabilidade
- Guardrail contra falsos positivos em códigos/tags inexistentes e testes multi-turno.
"""

from __future__ import annotations

import json
import statistics
import time
from collections import defaultdict
from pathlib import Path
from typing import Any, Dict, List

from src.agent import stream_diagnosis
from src.config import PROJECT_ROOT
from src.retriever import retrieve_context

# Cada caso: (id, categoria, pergunta_pt, expectativa_dict, history_opcional)
# expectativas possíveis:
#   dx_code: código DX200 esperado
#   drive_code: código em drive_plc_faults esperado
#   eplan_any: qualquer substring esperada em eplan_pages / eplan_devices / eplan_plc_io / eplan_terminals / eplan_bom / eplan_cross_links
#   manual_any: qualquer substring esperada em oem_manuals.source_doc
#   forbid_dx_code: garante que código inexistente não dê falso positivo
#   forbid_drive_exact: garante que código inexistente não case exatamente
TEST_CASES: List[Dict[str, Any]] = [
    # ==================== CAT 1: ROBÔ YASKAWA DX200 (1-10) ====================
    {"id": 1, "cat": "1_DX200_Robo", "q": "O robô 1 parou com alarme 0010 no controlador DX200", "exp": {"dx_code": "0010"}},
    {"id": 2, "cat": "1_DX200_Robo", "q": "Apareceu o alarme 0020 na tela do robô Yaskawa", "exp": {"dx_code": "0020"}},
    {"id": 3, "cat": "1_DX200_Robo", "q": "O robô 1 travou com alarme 0116 de comunicação", "exp": {"dx_code": "0116"}},
    {"id": 4, "cat": "1_DX200_Robo", "q": "Erro 0117 no controlador DX200, o que verificar?", "exp": {"dx_code": "0117"}},
    {"id": 5, "cat": "1_DX200_Robo", "q": "Alarme 4207 no robô DX200 durante movimento", "exp": {"dx_code": "4207"}},
    {"id": 6, "cat": "1_DX200_Robo", "q": "O robô 2 disparou proteção de colisão e não move", "exp": {"eplan_any": ["=RO/"]}},
    {"id": 7, "cat": "1_DX200_Robo", "q": "Como funciona o circuito de emergência e desligamento em grupo dos robôs?", "exp": {"eplan_any": ["=RO/1", "=RO/2", "=RO/3"]}},
    {"id": 8, "cat": "1_DX200_Robo", "q": "Onde vejo o módulo de entradas e saídas DI/DO do robô 1?", "exp": {"eplan_any": ["=RO/10", "=RO/"]}},
    {"id": 9, "cat": "1_DX200_Robo", "q": "Falha de comunicação entre placa YCP21 e placa de segurança no DX200", "exp": {"dx_any": True}},
    {"id": 10, "cat": "1_DX200_Robo", "q": "Válvulas pneumáticas da garra do robô 1 não atuam", "exp": {"eplan_any": ["=PN/4", "=RO"]}},

    # ==================== CAT 2: SERVODRIVES SEW MDX61B (11-20) ====================
    {"id": 11, "cat": "2_SEW_Servodrives", "q": "Servodrive SEW apresentou erro F01 sobrecorrente", "exp": {"drive_code": "F01"}},
    {"id": 12, "cat": "2_SEW_Servodrives", "q": "O inversor MDX61B deu falha F03 fuga à terra", "exp": {"drive_code": "F03"}},
    {"id": 13, "cat": "2_SEW_Servodrives", "q": "Erro F04 no chopper de frenagem do servodrive", "exp": {"drive_code": "F04"}},
    {"id": 14, "cat": "2_SEW_Servodrives", "q": "Servodrive com alarme F06 falta de fase na alimentação", "exp": {"drive_code": "F06"}},
    {"id": 15, "cat": "2_SEW_Servodrives", "q": "Falha F07 sobretensão no barramento CC do servodrive", "exp": {"drive_code": "F07"}},
    {"id": 16, "cat": "2_SEW_Servodrives", "q": "O servodrive da mesa giratória do gravador 1 travou com erro F08", "exp": {"drive_code": "F08"}},
    {"id": 17, "cat": "2_SEW_Servodrives", "q": "Erro F11 sobretemperatura no servodrive SEW", "exp": {"drive_code": "F11"}},
    {"id": 18, "cat": "2_SEW_Servodrives", "q": "O eixo X do gravador deu erro F14 de encoder", "exp": {"drive_code": "F14", "eplan_any": ["=ALG/17.a", "=SS5/"]}},
    {"id": 19, "cat": "2_SEW_Servodrives", "q": "Servodrive SEW mostra erro F28 timeout PROFINET", "exp": {"drive_code": "F28"}},
    {"id": 20, "cat": "2_SEW_Servodrives", "q": "Display do servodrive SEW está mostrando U e não habilita movimento (STO ativo)", "exp": {"drive_code": "U"}},

    # ==================== CAT 3: ESTEIRAS / 3RM1 / F023 (21-30) ====================
    {"id": 21, "cat": "3_Esteiras_3RM1", "q": "O transportador para ao fim de 5 segundos e aparece o erro F023", "exp": {"drive_code": "F23", "eplan_any": ["=ALG/80", "=SS2/", "=ZUF/"]}},
    {"id": 22, "cat": "3_Esteiras_3RM1", "q": "A partida de motor 3RM1 da esteira acendeu LED OVERLOAD vermelho", "exp": {"drive_code": "3RM1-OVERLOAD", "eplan_any": ["=ALG/80", "=ALG/81"]}},
    {"id": 23, "cat": "3_Esteiras_3RM1", "q": "Qual contato do relé de falha da partida Siemens 3RM1 abre em avaria?", "exp": {"drive_code": "3RM1-OVERLOAD", "eplan_any": ["=ALG/80", "=ALG/81"]}},
    {"id": 24, "cat": "3_Esteiras_3RM1", "q": "A esteira de saída Austragbaender no quadro SS2 não liga", "exp": {"eplan_any": ["=SS2/80", "=SS2/8"]}},
    {"id": 25, "cat": "3_Esteiras_3RM1", "q": "Esteira do gravador em =SS5/80 parou por proteção de motor", "exp": {"eplan_any": ["=SS5/80", "=SS5/8"]}},
    {"id": 26, "cat": "3_Esteiras_3RM1", "q": "Transportador da alimentação de tubos =ZUF/80 não parte", "exp": {"eplan_any": ["=ZUF/80", "=ZUF/8"]}},
    {"id": 27, "cat": "3_Esteiras_3RM1", "q": "Esteira de alimentação de manta =ZUF/85 desarmou", "exp": {"eplan_any": ["=ZUF/85", "=ZUF/"]}},
    {"id": 28, "cat": "3_Esteiras_3RM1", "q": "Esteira de peças reprovadas NIO no quadro SS5 não detecta peça", "exp": {"eplan_any": ["=SS5/191", "=SS2/127", "=ZUF/141"]}},
    {"id": 29, "cat": "3_Esteiras_3RM1", "q": "Motorstarter 3RM1 está com LED FAILURE piscando na esteira de entrada", "exp": {"drive_code": "3RM1-OVERLOAD"}},
    {"id": 30, "cat": "3_Esteiras_3RM1", "q": "Onde verifico o monitoramento de proteção de motor Motorschutzkontrolle no quadro SS3?", "exp": {"eplan_any": ["=SS3/8"]}},

    # ==================== CAT 4: CLP SIEMENS / PROFINET / I-O =UESI (31-40) ====================
    {"id": 31, "cat": "4_CLP_PROFINET_IO", "q": "LED BF piscando vermelho no CLP Siemens indicando falha PROFINET", "exp": {"drive_code": "PLC-BF", "eplan_any": ["=UESI/100", "=SS1/70"]}},
    {"id": 32, "cat": "4_CLP_PROFINET_IO", "q": "Cartão Failsafe do CLP Siemens está com LED SF aceso em falha de sistema", "exp": {"drive_code": "PLC-SF", "eplan_any": ["=SS1/70", "=UESI/"]}},
    {"id": 33, "cat": "4_CLP_PROFINET_IO", "q": "O que está ligado na entrada digital E2.0 do CLP?", "exp": {"eplan_any": ["E2.0", "=SS1/80", "=UESI/1"]}},
    {"id": 34, "cat": "4_CLP_PROFINET_IO", "q": "Qual sensor aciona a entrada E2.1 do CLP?", "exp": {"eplan_any": ["E2.1", "=SS1-41B1", "=SS1/80"]}},
    {"id": 35, "cat": "4_CLP_PROFINET_IO", "q": "A entrada E2.2 do CLP não acende quando aperto o botão amarelo da porta T1", "exp": {"eplan_any": ["E2.2", "=SS1-41B1"]}},
    {"id": 36, "cat": "4_CLP_PROFINET_IO", "q": "Qual componente envia sinal para a entrada digital E180.0?", "exp": {"eplan_any": ["E180.0", "180BE0R", "=SS5/180"]}},
    {"id": 37, "cat": "4_CLP_PROFINET_IO", "q": "Onde fica a alimentação 24VDC do CLP principal e dos cartões no quadro SS1?", "exp": {"eplan_any": ["=SS1/70", "=SS1/4.a", "=SS1/3"]}},
    {"id": 38, "cat": "4_CLP_PROFINET_IO", "q": "Preciso ver o diagrama da rede PROFINET interna do quadro SS2", "exp": {"eplan_any": ["=UESI/102"]}},
    {"id": 39, "cat": "4_CLP_PROFINET_IO", "q": "Falha de comunicação com estação remota ET 200 no quadro SS3", "exp": {"eplan_any": ["=UESI/103", "=UESI/"]}},
    {"id": 40, "cat": "4_CLP_PROFINET_IO", "q": "Falta 24VDC nos fusíveis de distribuição do quadro SS1", "exp": {"eplan_any": ["=SS1/4.a", "=SS1/3"]}},

    # ==================== CAT 5: PNEUMÁTICA & ILHAS DE VÁLVULAS (41-50) ====================
    {"id": 41, "cat": "5_Pneumatica", "q": "Sem tensão 24V na alimentação das ilhas de válvulas 1, 2 e 3", "exp": {"eplan_any": ["=PN/0"]}},
    {"id": 42, "cat": "5_Pneumatica", "q": "Baixa pressão de ar comprimido na unidade de conservação principal", "exp": {"eplan_any": ["=PN/1"]}},
    {"id": 43, "cat": "5_Pneumatica", "q": "A válvula individual da porta elevatória Hubtuer não aciona", "exp": {"eplan_any": ["=PN/2"]}},
    {"id": 44, "cat": "5_Pneumatica", "q": "Falta ar comprimido na alimentação do gravador Beschrifter", "exp": {"eplan_any": ["=PN/3", "=PN/9", "=PN/10"]}},
    {"id": 45, "cat": "5_Pneumatica", "q": "O sensor =SS5-190BD1V do gravador 1 não confirma peça fixada", "exp": {"eplan_any": ["=PN/10", "=SS5/190", "190BD1V"]}},
    {"id": 46, "cat": "5_Pneumatica", "q": "O cilindro 10A1 e a válvula 10Y1 na ilha 1 do gravador não avançam", "exp": {"eplan_any": ["=PN/10", "10Y1", "10A1"]}},
    {"id": 47, "cat": "5_Pneumatica", "q": "O sensor =SS5-180BE0R não indica prato de fixação aberto no gravador 1", "exp": {"eplan_any": ["180BE0R", "=PN/10", "=SS5/180"]}},
    {"id": 48, "cat": "5_Pneumatica", "q": "Cilindro de fixar manta 20A7 e válvula 20Y7 na ilha de válvulas 2 não atuam", "exp": {"eplan_any": ["=PN/20", "20Y7", "20A7"]}},
    {"id": 49, "cat": "5_Pneumatica", "q": "Problema pneumático na ilha de válvulas 3 das ferramentas", "exp": {"eplan_any": ["=PN/29", "=PN/30", "=PN/31"]}},
    {"id": 50, "cat": "5_Pneumatica", "q": "Ilha de válvulas da estação de alimentação =ZUF+PN/9 sem ar de comando", "exp": {"eplan_any": ["=ZUF+PN/9", "=ZUF+PN/"]}},

    # ==================== CAT 6: SEGURANÇA / EUCHNER MGB / EMERGÊNCIA (51-60) ====================
    {"id": 51, "cat": "6_Seguranca_MGB", "q": "A porta de segurança T1 Euchner MGB não libera e indica falha em E2.1", "exp": {"eplan_any": ["E2.1", "=SS1/80", "=UESI/1"], "manual_any": ["Euchner"]}},
    {"id": 52, "cat": "6_Seguranca_MGB", "q": "Onde estão os bornes das portas de segurança MGB no esquema elétrico?", "exp": {"eplan_any": ["=SS1/40", "=SS1/11"]}},
    {"id": 53, "cat": "6_Seguranca_MGB", "q": "A chave seletora das portas de segurança MGB não permite rearme", "exp": {"eplan_any": ["=SS1/16", "=SS1/11"], "manual_any": ["Euchner"]}},
    {"id": 54, "cat": "6_Seguranca_MGB", "q": "Como configurar os DIP-switches da chave de porta Euchner MGB?", "exp": {"manual_any": ["Euchner"]}},
    {"id": 55, "cat": "6_Seguranca_MGB", "q": "O circuito de parada de emergência Not-Halt no quadro SS1 não rearma", "exp": {"eplan_any": ["=SS1/10", "=SS1/18"]}},
    {"id": 56, "cat": "6_Seguranca_MGB", "q": "Botoeira de emergência da estação de carga e descarga acionada", "exp": {"eplan_any": ["=SS1/18", "=SS1/10"]}},
    {"id": 57, "cat": "6_Seguranca_MGB", "q": "O scanner laser de segurança 1 e 2 está bloqueando a máquina", "exp": {"eplan_any": ["=SS1/39"]}},
    {"id": 58, "cat": "6_Seguranca_MGB", "q": "Relé de segurança das portas elevatórias Hubtueren em =SS1/14 não atraca", "exp": {"eplan_any": ["=SS1/14"]}},
    {"id": 59, "cat": "6_Seguranca_MGB", "q": "Troca de sinal de emergência Not-Halt com a estação de alimentação ZUF falhou", "exp": {"eplan_any": ["=ZUF/38", "=SS1/10"]}},
    {"id": 60, "cat": "6_Seguranca_MGB", "q": "As ilhas de válvulas e reguladores desligaram pelo circuito de segurança =SS1/17", "exp": {"eplan_any": ["=SS1/17"]}},

    # ==================== CAT 7: CLIMATIZADOR RITTAL SK (61-70) ====================
    {"id": 61, "cat": "7_Climatizador_Rittal", "q": "O display do climatizador Rittal mostra código A1", "exp": {"drive_code": "A1", "eplan_any": ["=ALG/16"]}},
    {"id": 62, "cat": "7_Climatizador_Rittal", "q": "O climatizador do painel elétrico SS2 mostrou erro A2 no display", "exp": {"drive_code": "A2", "eplan_any": ["=ALG/16"], "manual_any": ["Rittal"]}},
    {"id": 63, "cat": "7_Climatizador_Rittal", "q": "Climatizador Rittal exibindo alarme A3 de filtro", "exp": {"drive_code": "A3", "eplan_any": ["=ALG/16"]}},
    {"id": 64, "cat": "7_Climatizador_Rittal", "q": "Ar-condicionado do painel com código A5 de congelamento", "exp": {"drive_code": "A5"}},
    {"id": 65, "cat": "7_Climatizador_Rittal", "q": "Erro A6 de alta pressão no compressor do climatizador Rittal", "exp": {"drive_code": "A6"}},
    {"id": 66, "cat": "7_Climatizador_Rittal", "q": "Alarme A8 nível de condensado no ar-condicionado do painel", "exp": {"drive_code": "A8"}},
    {"id": 67, "cat": "7_Climatizador_Rittal", "q": "Ventilador interno do climatizador Rittal em falha código A13", "exp": {"drive_code": "A13"}},
    {"id": 68, "cat": "7_Climatizador_Rittal", "q": "Climatizador Rittal apresentou erro A15 sobrecarga do compressor", "exp": {"drive_code": "A15"}},
    {"id": 69, "cat": "7_Climatizador_Rittal", "q": "Código A16 falha de tensão no climatizador do quadro SS5", "exp": {"drive_code": "A16", "eplan_any": ["=ALG/16", "=SS5/2"]}},
    {"id": 70, "cat": "7_Climatizador_Rittal", "q": "Como fazer inspeção e manutenção preventiva do climatizador Rittal SK 3383?", "exp": {"manual_any": ["Rittal"]}},

    # ==================== CAT 8: BORRIES, FLINTEC FT-10, SCANNER ID40 (71-80) ====================
    {"id": 71, "cat": "8_Perifericos_OEM", "q": "Falha no software LDM-Makro do gravador Borries SOB-LDM20.0", "exp": {"manual_any": ["Borries"]}},
    {"id": 72, "cat": "8_Perifericos_OEM", "q": "O eixo Y de ajuste do gravador 1 em =SS5/21 não movimenta", "exp": {"eplan_any": ["=SS5/21"]}},
    {"id": 73, "cat": "8_Perifericos_OEM", "q": "A balança e medição de força Flintec FT-10 não estabiliza a leitura", "exp": {"eplan_any": ["=SS2/105"], "manual_any": ["Flintec"]}},
    {"id": 74, "cat": "8_Perifericos_OEM", "q": "Onde fica ligado eletricamente o módulo de força Flintec no esquema?", "exp": {"eplan_any": ["=SS2/105"]}},
    {"id": 75, "cat": "8_Perifericos_OEM", "q": "Como calibrar ou configurar o indicador de processo Flintec FT-10?", "exp": {"manual_any": ["Flintec"]}},
    {"id": 76, "cat": "8_Perifericos_OEM", "q": "O scanner MicroHAWK ID-40 não consegue ler o código DataMatrix da peça", "exp": {"manual_any": ["ID40"], "eplan_any": ["=SS2/13", "=SS5/13"]}},
    {"id": 77, "cat": "8_Perifericos_OEM", "q": "Quais são as especificações elétricas e de comunicação serial do scanner ID40?", "exp": {"manual_any": ["ID40"]}},
    {"id": 78, "cat": "8_Perifericos_OEM", "q": "O acionamento do eixo Z do scanner em =SS5/35 travou", "exp": {"eplan_any": ["=SS5/35"]}},
    {"id": 79, "cat": "8_Perifericos_OEM", "q": "Onde encontro instruções de operação em modo setup da máquina RC1-50P?", "exp": {"manual_any": ["Dokumentation RC1-50P"]}},
    {"id": 80, "cat": "8_Perifericos_OEM", "q": "Qual o procedimento geral de troubleshooting de distúrbios no manual da RC1-50P?", "exp": {"manual_any": ["Dokumentation RC1-50P"]}},

    # ==================== CAT 9: BORNES, CONECTORES, BOM E REFS CRUZADAS (81-90) ====================
    {"id": 81, "cat": "9_Bornes_BOM_XRef", "q": "Quais conexões passam pela régua de bornes =RO+RC11-3X1.1?", "exp": {"eplan_any": ["=RO+RC11-3X1.1", "3X1.1"]}},
    {"id": 82, "cat": "9_Bornes_BOM_XRef", "q": "Preciso ver a régua de bornes de sinais do quadro SS2 em =SS2/100", "exp": {"eplan_any": ["=SS2/100"]}},
    {"id": 83, "cat": "9_Bornes_BOM_XRef", "q": "Onde está a régua de bornes de sinais do quadro SS5?", "exp": {"eplan_any": ["=SS5/100"]}},
    {"id": 84, "cat": "9_Bornes_BOM_XRef", "q": "Qual a codificação dos conectores dos quadros elétricos em =ALG/13?", "exp": {"eplan_any": ["=ALG/13"]}},
    {"id": 85, "cat": "9_Bornes_BOM_XRef", "q": "Preciso ver a pinagem de fiação dos motores de servoeixos em =ALG/17", "exp": {"eplan_any": ["=ALG/17"]}},
    {"id": 86, "cat": "9_Bornes_BOM_XRef", "q": "Qual a especificação do cartão 6ES7 323-1BL00-0AA0 no esquema?", "exp": {"eplan_any": ["6ES7", "=UESI/1", "=SS1/70"]}},
    {"id": 87, "cat": "9_Bornes_BOM_XRef", "q": "Onde aparece o componente -20Q1 do acionamento do gravador 1?", "exp": {"eplan_any": ["=SS5/20", "20Q1"]}},
    {"id": 88, "cat": "9_Bornes_BOM_XRef", "q": "Quero rastrear a tag -10A0 da ilha de válvulas 1", "exp": {"eplan_any": ["10A0", "=PN/0", "=RO"]}},
    {"id": 89, "cat": "9_Bornes_BOM_XRef", "q": "Onde fica o módulo IO-Link da garra servo do robô?", "exp": {"eplan_any": ["=SS3/140"]}},
    {"id": 90, "cat": "9_Bornes_BOM_XRef", "q": "Onde fica a estação de descarga e parada de emergência de saída =ABS?", "exp": {"eplan_any": ["=ABS", "=SS1/18"]}},

    # ==================== CAT 10: CASOS EXTREMOS, GÍRIAS, MULTI-TURNO & GUARDRAIL (91-100) ====================
    {"id": 91, "cat": "10_Edge_Guardrail", "q": "Apareceu o código de erro inexistente F999 na máquina", "exp": {"forbid_drive_exact": "F999", "forbid_dx_code": "9999"}},
    {"id": 92, "cat": "10_Edge_Guardrail", "q": "Alarme 9876 no robô DX200 (teste de código inexistente)", "exp": {"forbid_dx_code": "9876"}},
    {"id": 93, "cat": "10_Edge_Guardrail", "q": "O disjuntor fictício QF999 está desarmando toda hora", "exp": {"forbid_device_exact": "QF999"}},
    {"id": 94, "cat": "10_Edge_Guardrail", "q": "O pistão do carimbador não desce e a tampa acústica não fecha", "exp": {"eplan_any": ["=PN/10", "=PN/9", "=SS5/"]}},
    {"id": 95, "cat": "10_Edge_Guardrail", "q": "Deu pau no leitor de código de barras da estação de gravação", "exp": {"manual_any": ["ID40"], "eplan_any": ["=SS5/13", "=SS2/13"]}},
    {"id": 96, "cat": "10_Edge_Guardrail", "q": "O lubrifil principal tá sem pressão de ar na entrada da máquina", "exp": {"eplan_any": ["=PN/1", "=PN/"]}},
    {"id": 97, "cat": "10_Edge_Guardrail", "q": "A máquina inteira parou e o painel está muito quente", "exp": {"eplan_any": ["=ALG/16", "=SS1/2", "=SS2/2"], "manual_any": ["Rittal"]}},
    {
        "id": 98,
        "cat": "10_Edge_Guardrail",
        "q": "Sim, o LED OVERLOAD do 3RM1 está aceso em vermelho e o motor está quente",
        "history": [
            {"role": "user", "content": "O transportador para ao fim de 5 segundos e aparece o erro F023"},
            {"role": "assistant", "content": "Verifique os LEDs do motorstarter Siemens 3RM1 em =ALG/80."},
        ],
        "exp": {"drive_code": "3RM1-OVERLOAD"},
    },
    {
        "id": 99,
        "cat": "10_Edge_Guardrail",
        "q": "Medi 24V no pino 1 e 0V no pino 4 do pressostato",
        "history": [
            {"role": "user", "content": "O sensor =SS5-190BD1V do gravador 1 não confirma peça fixada"},
            {"role": "assistant", "content": "Verifique 24VDC nos pinos 1 (BN), 3 (BU) e sinal no pino 4 (SW) de =SS5-190BD1V em =SS5/190."},
        ],
        "exp": {"eplan_any": ["190BD1V", "=PN/10", "=SS5/190"]},
    },
    {
        "id": 100,
        "cat": "10_Edge_Guardrail",
        "q": "A porta está fechada mas o LED da entrada E2.1 continua aceso indicando falha",
        "history": [
            {"role": "user", "content": "A porta de segurança T1 Euchner MGB não libera e indica falha em E2.1"},
            {"role": "assistant", "content": "Verifique se a porta T1 está fechada e o sinal =SS1-41B1:OI em E2.1."},
        ],
        "exp": {"eplan_any": ["E2.1", "=SS1-41B1", "=SS1/80"]},
    },
]


def _serialize_eplan_haystack(bundle: Dict[str, Any]) -> str:
    parts = []
    for p in bundle["eplan_pages"]:
        parts.append(f"{p['eplan_page_id']} {p['title']} {p.get('snippet', '')[:400]}")
    for d in bundle["eplan_devices"]:
        parts.append(f"{d['full_tag']} {d['bmk']} {d['eplan_ref']}")
    for io in bundle["eplan_plc_io"]:
        parts.append(f"{io['io_address']} {io['eplan_ref']} {io['device_pin']} {io['description_de']} {io['module_part']}")
    for t in bundle["eplan_terminals"]:
        parts.append(f"{t['terminal_strip']} {t['target_left']} {t['target_right']} {t['eplan_ref']}")
    for b in bundle["eplan_bom"]:
        parts.append(f"{b['bmk']} {b['part_number']} {b['manufacturer']} {b['designation']}")
    for lk in bundle["eplan_cross_links"]:
        parts.append(f"{lk['src_id']} {lk['src_label']} {lk['dst_id']} {lk['dst_title']}")
    return " | ".join(parts).upper()


def evaluate_case(tc: Dict[str, Any], do_crop: bool) -> Dict[str, Any]:
    history = tc.get("history", [])
    q = tc["q"]

    # Se do_crop=True, gera 1 recorte 300 DPI real para validar renderização; senão testa SQLite puro
    t0 = time.perf_counter()
    if do_crop:
        bundle, gen = stream_diagnosis(query_pt=q, history=history, provider="offline", max_crops=1)
        resp = "".join(gen)
    else:
        # Enriquecimento multi-turno idêntico ao agent.py
        sq = q
        if history:
            first_u = next((m["content"] for m in history if m["role"] == "user"), "")
            if first_u and len(q) < 90:
                sq = f"{q} | contexto anterior: {first_u[:140]}"
        bundle = retrieve_context(query_pt=sq, generate_crops=False, max_crops=0)
        from src.agent import _format_offline_fallback_pt
        resp = _format_offline_fallback_pt(q, bundle)
    wall_ms = round((time.perf_counter() - t0) * 1000, 1)

    exp = tc["exp"]
    reasons: List[str] = []

    # 1. Verifica gabarito de recuperação
    if "dx_code" in exp:
        got = [a["code"] for a in bundle["dx200_alarms"]]
        if exp["dx_code"] not in got:
            reasons.append(f"DX200 esperado={exp['dx_code']} obtido={got}")
    if exp.get("dx_any"):
        if not bundle["dx200_alarms"]:
            reasons.append("Esperado algum alarme DX200 por sintoma, obtido=0")

    if "drive_code" in exp:
        got = [d["code"].upper() for d in bundle["drive_plc_faults"]]
        if exp["drive_code"].upper() not in got:
            reasons.append(f"Drive/CLP esperado={exp['drive_code']} obtido={got}")

    if "eplan_any" in exp:
        hay = _serialize_eplan_haystack(bundle)
        if not any(tok.upper() in hay for tok in exp["eplan_any"]):
            got_pages = [p["eplan_page_id"] for p in bundle["eplan_pages"]]
            reasons.append(f"EPLAN esperado um de {exp['eplan_any']}, obtido págs={got_pages}")

    if "manual_any" in exp:
        got_docs = " ".join(m["source_doc"] for m in bundle["oem_manuals"]).upper()
        if not any(tok.upper() in got_docs for tok in exp["manual_any"]):
            reasons.append(f"Manual esperado um de {exp['manual_any']}, obtido={[m['source_doc'] for m in bundle['oem_manuals']]}")

    # Guardrails negativos (zero falso positivo em códigos inexistentes!)
    if "forbid_dx_code" in exp:
        got = [a["code"] for a in bundle["dx200_alarms"]]
        if exp["forbid_dx_code"] in got:
            reasons.append(f"Falso positivo DX200 para {exp['forbid_dx_code']}")
    if "forbid_drive_exact" in exp:
        got = [d["code"].upper() for d in bundle["drive_plc_faults"]]
        if exp["forbid_drive_exact"].upper() in got:
            reasons.append(f"Falso positivo Drive para {exp['forbid_drive_exact']}")
    if "forbid_device_exact" in exp:
        got = [d["full_tag"].upper() for d in bundle["eplan_devices"]]
        if any(exp["forbid_device_exact"].upper() in g for g in got):
            reasons.append(f"Falso positivo Dispositivo para {exp['forbid_device_exact']}")

    # 2. Verifica estrutura obrigatória das 5 secções em Português
    req_sections = [
        "### 1. Diagnóstico",
        "### 2. Guia Prático",
        "### 3. Contexto Técnico",
        "### 4. Rastreabilidade Obrigatória",
        "### 5. Próxima Pergunta",
    ]
    missing_sec = [s for s in req_sections if s not in resp]
    if missing_sec:
        reasons.append(f"Secções faltantes: {missing_sec}")

    # 3. Verifica recorte 300 DPI quando solicitado
    crop_ok = True
    if do_crop and bundle["crops"]:
        crop_ok = all(Path(c["image_path"]).exists() for c in bundle["crops"])
        if not crop_ok:
            reasons.append("Arquivo PNG do recorte 300 DPI não foi gravado")

    return {
        "id": tc["id"],
        "cat": tc["cat"],
        "q": q,
        "passed": len(reasons) == 0,
        "reasons": reasons,
        "db_ms": bundle["timing_ms"]["db_search_ms"],
        "crop_ms": bundle["timing_ms"]["crop_render_ms"],
        "wall_ms": wall_ms,
        "counts": {
            "dx200": len(bundle["dx200_alarms"]),
            "drive_plc": len(bundle["drive_plc_faults"]),
            "eplan_pages": len(bundle["eplan_pages"]),
            "io": len(bundle["eplan_plc_io"]),
            "links": len(bundle["eplan_cross_links"]),
            "oem": len(bundle["oem_manuals"]),
            "crops": len(bundle["crops"]),
        },
        "top_pages": [p["eplan_page_id"] for p in bundle["eplan_pages"][:3]],
    }


def main() -> None:
    assert len(TEST_CASES) == 100, f"Esperado 100 casos, encontrado {len(TEST_CASES)}"
    t_all = time.perf_counter()
    results = []
    # Gera recortes reais em 300 DPI em 20 das 100 perguntas (2 por categoria: IDs terminados em 1 e 5)
    for tc in TEST_CASES:
        do_crop = (tc["id"] % 10 in (1, 5))
        results.append(evaluate_case(tc, do_crop=do_crop))

    total_time = time.perf_counter() - t_all
    passed = [r for r in results if r["passed"]]
    failed = [r for r in results if not r["passed"]]

    db_times = [r["db_ms"] for r in results]
    crop_times = [r["crop_ms"] for r in results if r["counts"]["crops"] > 0]

    by_cat = defaultdict(lambda: {"pass": 0, "total": 0})
    for r in results:
        by_cat[r["cat"]]["total"] += 1
        if r["passed"]:
            by_cat[r["cat"]]["pass"] += 1

    print("=" * 76)
    print(f"RESULTADO DO BENCHMARK DE 100 PERGUNTAS (Tempo total: {total_time:.1f}s)")
    print("=" * 76)
    print(f"TAXA DE ACERTO GLOBAL: {len(passed)}/100 ({len(passed):.1f}%) | Falhas: {len(failed)}")
    print(
        f"LATÊNCIA BUSCA (SQLite+Grafo+BM25): média={statistics.mean(db_times):.1f} ms | "
        f"p50={statistics.median(db_times):.1f} ms | p95={sorted(db_times)[94]:.1f} ms | máx={max(db_times):.1f} ms"
    )
    if crop_times:
        print(
            f"LATÊNCIA RECORTE 300 DPI ({len(crop_times)} imagens): média={statistics.mean(crop_times):.1f} ms | "
            f"p50={statistics.median(crop_times):.1f} ms | máx={max(crop_times):.1f} ms"
        )

    print("\n--- Desempenho por Categoria ---")
    for cat in sorted(by_cat.keys()):
        d = by_cat[cat]
        print(f"  {cat:25s}: {d['pass']:2d}/{d['total']:2d} ({d['pass']/d['total']*100:5.1f}%)")

    if failed:
        print(f"\n--- Detalhe das Falhas ({len(failed)}) ---")
        for f in failed:
            print(f"  [Q{f['id']:03d} | {f['cat']}] {f['q']}")
            print(f"     Motivo: {'; '.join(f['reasons'])} | top_pages={f['top_pages']}")

    report_path = PROJECT_ROOT / "data" / "benchmark_100_report.json"
    report_path.write_text(
        json.dumps(
            {
                "total": len(results),
                "passed": len(passed),
                "failed": len(failed),
                "pass_rate_pct": round(len(passed) / len(results) * 100, 1),
                "db_latency_ms": {
                    "mean": round(statistics.mean(db_times), 1),
                    "p50": round(statistics.median(db_times), 1),
                    "p95": round(sorted(db_times)[94], 1),
                    "max": round(max(db_times), 1),
                },
                "by_category": dict(by_cat),
                "failures": failed,
                "results": results,
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    print(f"\nRelatório detalhado salvo em: {report_path}")


if __name__ == "__main__":
    main()
