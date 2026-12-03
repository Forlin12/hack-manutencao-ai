"""Catálogo técnico estruturado de CLPs, Servodrives, Partidas de Motor e Climatizadores
instalados na máquina RC1-50P-16001 (confirmados pela BOM do esquema EPLAN 14-01E422737.pdf).

Equipamentos confirmados na BOM:
- Servodrives: SEW-EURODRIVE MOVIDRIVE B (MDX61B0055-5A3-4-00 / MDX61B0110-5A3-4-00 PROFINET)
- CLPs: Siemens SIMATIC S7-300 CPU 317-2 PN/DP (6ES7 317-2EK14-0AB0) e ET 200SP CPU 1512SP F-1 PN (6ES7 512-1SK01-0AB0)
- Partidas de motor (esteiras/transportadores): Siemens SIRIUS 3RM1 (3RM1002-1AA04 / 3RM1202-1AA04) — também em =ALG/80..81
- Climatizadores de painel: Rittal SK 33xx (tabela A1..A19 extraída diretamente de =ALG/16 + Rittal Dachklima DE.pdf)
"""

DRIVE_PLC_FAULTS = [
    # =========================================================================
    # 1. SEW-EURODRIVE MOVIDRIVE® MDX60B/61B (Referência Oficial do Fabricante)
    # =========================================================================
    {
        "equipment": "SEW MOVIDRIVE MDX61B",
        "domain": "servodrive",
        "code": "F01",
        "aliases": "F001,01,E01,OVERCURRENT",
        "title_pt": "Sobrecorrente no estágio de saída",
        "description_pt": "Corrente na saída do inversor SEW MOVIDRIVE MDX61B excedeu o limite permitido (curto-circuito, falha de isolação, freio mecânico travado ou rampa muito rápida).",
        "remedy_pt": (
            "1. Verificar se o freio eletromagnético do servomotor está liberando (medir tensão no módulo de freio BMV5 / saída DB00).\n"
            "2. Desconectar o cabo de potência do motor nos bornes U/V/W e testar isolação com megôhmetro (curto entre fases ou fase-terra).\n"
            "3. Verificar travamento mecânico no eixo/redutor (ex.: mesa giratória ou fuso travado).\n"
            "4. Conferir se o cabo do motor ou conector X15 está danificado ou com umidade."
        ),
        "eplan_pages": "=SS2/20..31,=SS3/20..51,=SS5/20..71,=ZUF/50,=ALG/17",
        "source_doc": "Referência Técnica SEW-EURODRIVE MOVIDRIVE MDX60B/61B (equipamento confirmado na BOM de 14-01E422737.pdf)",
        "source_section": "Tabela de Falhas SEW MDX61B — Código F01",
    },
    {
        "equipment": "SEW MOVIDRIVE MDX61B",
        "domain": "servodrive",
        "code": "F03",
        "aliases": "F003,03,EARTH FAULT",
        "title_pt": "Fuga à terra (curto-circuito fase-terra)",
        "description_pt": "Detectada fuga de corrente à terra no cabo de potência do motor, no enrolamento do servomotor ou no estágio de saída do MDX61B.",
        "remedy_pt": (
            "1. Isolar o motor nos bornes U/V/W do MDX61B e medir resistência de isolação entre fases e PE.\n"
            "2. Inspecionar conectores do motor (=ALG/17) quanto à entrada de óleo, cavaco ou umidade.\n"
            "3. Se a falha persistir sem o motor conectado, o estágio de potência do MDX61B está danificado."
        ),
        "eplan_pages": "=ALG/17,=SS2/20..31,=SS3/20..51,=SS5/20..71",
        "source_doc": "Referência Técnica SEW-EURODRIVE MOVIDRIVE MDX60B/61B (equipamento confirmado na BOM de 14-01E422737.pdf)",
        "source_section": "Tabela de Falhas SEW MDX61B — Código F03",
    },
    {
        "equipment": "SEW MOVIDRIVE MDX61B",
        "domain": "servodrive",
        "code": "F04",
        "aliases": "F004,04,BRAKE CHOPPER",
        "title_pt": "Falha no chopper de frenagem",
        "description_pt": "Potência regenerativa excessiva, resistor de frenagem em curto/aberto ou resistência ôhmica abaixo do mínimo permitido.",
        "remedy_pt": (
            "1. Medir a resistência do resistor de frenagem nos bornes +R/-R do MDX61B (com energia desligada e barramento descarregado).\n"
            "2. Verificar se há curto nos cabos do resistor de frenagem.\n"
            "3. Aumentar levemente o tempo de rampa de desaceleração caso o eixo esteja freando carga inercial excessiva."
        ),
        "eplan_pages": "=SS2/20..31,=SS3/20..51,=SS5/20..71",
        "source_doc": "Referência Técnica SEW-EURODRIVE MOVIDRIVE MDX60B/61B (equipamento confirmado na BOM de 14-01E422737.pdf)",
        "source_section": "Tabela de Falhas SEW MDX61B — Código F04",
    },
    {
        "equipment": "SEW MOVIDRIVE MDX61B",
        "domain": "servodrive",
        "code": "F06",
        "aliases": "F006,06,PHASE FAILURE,FALTA FASE",
        "title_pt": "Falta de fase na alimentação trifásica",
        "description_pt": "Uma das fases L1/L2/L3 de entrada 400V AC do servodrive MDX61B caiu ou está desequilibrada.",
        "remedy_pt": (
            "1. Verificar o disjuntor-motor / seccionador de proteção da alimentação do drive (ex.: -20Q1 na respectiva folha de acionamento).\n"
            "2. Medir tensão trifásica L1-L2, L2-L3, L3-L1 na entrada X1 do MDX61B e nos bornes da régua de alimentação (ex.: 20X3).\n"
            "3. Conferir contator principal de potência / parada segura (=SS1/17, =SS3/3.a, =SS5/3.a)."
        ),
        "eplan_pages": "=SS1/17,=SS3/3.a,=SS5/3.a,=SS5/20",
        "source_doc": "Referência Técnica SEW-EURODRIVE MOVIDRIVE MDX60B/61B (equipamento confirmado na BOM de 14-01E422737.pdf)",
        "source_section": "Tabela de Falhas SEW MDX61B — Código F06",
    },
    {
        "equipment": "SEW MOVIDRIVE MDX61B",
        "domain": "servodrive",
        "code": "F07",
        "aliases": "F007,07,DC LINK OVERVOLTAGE,SOBRETENSAO",
        "title_pt": "Sobretensão no barramento CC (DC-Link)",
        "description_pt": "Tensão do circuito intermediário CC ultrapassou o limite durante frenagem ou por sobretensão na rede elétrica.",
        "remedy_pt": (
            "1. Verificar integridade e conexão do resistor de frenagem (+R/-R) — resistor aberto impede dissipar energia regenerativa.\n"
            "2. Medir tensão da rede trifásica (400V ±10%).\n"
            "3. Conferir se houve parada abrupta mecânica ou rampa de desaceleração excessivamente curta."
        ),
        "eplan_pages": "=SS2/20..31,=SS3/20..51,=SS5/20..71",
        "source_doc": "Referência Técnica SEW-EURODRIVE MOVIDRIVE MDX60B/61B (equipamento confirmado na BOM de 14-01E422737.pdf)",
        "source_section": "Tabela de Falhas SEW MDX61B — Código F07",
    },
    {
        "equipment": "SEW MOVIDRIVE MDX61B",
        "domain": "servodrive",
        "code": "F08",
        "aliases": "F008,08,SPEED MONITORING,VELOCIDADE,TRAVAMENTO",
        "title_pt": "Falha no monitoramento de velocidade (eixo travado / sobrecarga)",
        "description_pt": "O servodrive atingiu o limite de corrente por tempo superior ao configurado sem conseguir manter a velocidade comandada (típico de obstrução mecânica, freio preso ou falha de encoder).",
        "remedy_pt": (
            "1. Inspecionar obstrução mecânica, colisão ou excesso de atrito no eixo (mesa giratória, fuso ou guia linear).\n"
            "2. Verificar se o freio do motor (BMV5 / saída DB00) está efetivamente abrindo (medir tensão na bobina do freio).\n"
            "3. Conferir conexão e blindagem do cabo do encoder/resolver (X15 — ver esquema =ALG/17.a).\n"
            "4. Verificar se não falta fase no cabo de potência do motor U/V/W."
        ),
        "eplan_pages": "=ALG/17,=ALG/17.a,=SS2/20..31,=SS3/20..51,=SS5/20..71",
        "source_doc": "Referência Técnica SEW-EURODRIVE MOVIDRIVE MDX60B/61B (equipamento confirmado na BOM de 14-01E422737.pdf)",
        "source_section": "Tabela de Falhas SEW MDX61B — Código F08",
    },
    {
        "equipment": "SEW MOVIDRIVE MDX61B",
        "domain": "servodrive",
        "code": "F11",
        "aliases": "F011,11,OVERTEMPERATURE,SOBRETEMPERATURA",
        "title_pt": "Sobretemperatura no dissipador do inversor",
        "description_pt": "Temperatura interna do estágio de potência do MDX61B excedeu o limite térmico.",
        "remedy_pt": (
            "1. Verificar funcionamento do climatizador Rittal do painel (=SS1/2, =SS2/2, =SS3/2, =SS5/2) e código no display (=ALG/16).\n"
            "2. Limpar filtros de ar do painel e verificar se o ventilador interno do MDX61B está girando.\n"
            "3. Verificar se a porta do painel está bem fechada e se há ciclo de carga anormal no eixo."
        ),
        "eplan_pages": "=ALG/16,=SS1/2,=SS2/2,=SS3/2,=SS5/2",
        "source_doc": "Referência Técnica SEW-EURODRIVE MOVIDRIVE MDX60B/61B (equipamento confirmado na BOM de 14-01E422737.pdf)",
        "source_section": "Tabela de Falhas SEW MDX61B — Código F11",
    },
    {
        "equipment": "SEW MOVIDRIVE MDX61B",
        "domain": "servodrive",
        "code": "F14",
        "aliases": "F014,14,ENCODER,GEBER",
        "title_pt": "Falha de encoder / realimentação de posição",
        "description_pt": "Perda de sinal, cabo partido, curto-circuito ou falha de comunicação com o encoder/resolver do servomotor (conector X15).",
        "remedy_pt": (
            "1. Verificar aperto, pinos amassados e continuidade do conector de encoder X15 no MDX61B e no motor (seguir pinagem em =ALG/17.a GEBERVERDRAHTUNG SERVOACHSEN).\n"
            "2. Verificar se o cabo do encoder em esteira porta-cabos sofreu fadiga/rompimento.\n"
            "3. Conferir aterramento da malha de blindagem do cabo do encoder."
        ),
        "eplan_pages": "=ALG/17.a,=SS2/20..31,=SS3/20..51,=SS5/20..71",
        "source_doc": "Referência Técnica SEW-EURODRIVE MOVIDRIVE MDX60B/61B (equipamento confirmado na BOM de 14-01E422737.pdf)",
        "source_section": "Tabela de Falhas SEW MDX61B — Código F14",
    },
    {
        "equipment": "SEW MOVIDRIVE MDX61B",
        "domain": "servodrive",
        "code": "F23",
        "aliases": "F023,23,F28,PROFINET,FIELDBUS,TRANSPORTADOR",
        "title_pt": "Erro de diagnóstico / comunicação ou falha de acionamento (código F23/F023)",
        "description_pt": (
            "Atenção de rastreabilidade: no catálogo oficial SEW MOVIDRIVE MDX61B, F23 não é um código padrão de potência (códigos comuns são F01..F14, F28 Fieldbus Timeout, F31 TF, F42 Lag Error, F84 Proteção Motor); "
            "porém em drives Siemens/IHMs de linha, F023/F23 costuma indicar falha de saída/sobrecorrente ou timeout de monitoramento de movimento/transporte."
        ),
        "remedy_pt": (
            "1. Confirmar em qual visor aparece exatamente 'F023': no display de 7 segmentos do servodrive SEW MDX61B, na IHM principal (PC 827D) ou em um módulo Siemens.\n"
            "2. Se for parada do transportador após ~5 segundos: verificar na partida de motor Siemens 3RM1 (=ALG/80-81, =SS2/80, =SS5/80, =ZUF/80..88) se o LED OVERLOAD ou FAILURE acendeu.\n"
            "3. Verificar sensores de fim de curso/presença de peça da esteira na entrada digital correspondente (=UESI) — muitos CLPs derrubam o transportador em 5s por timeout de sensor de peça/rotação.\n"
            "4. Conferir disjuntor-motor/proteção térmica na folha MOTORSCHUTZKONTROLLE (=SS2/8, =SS3/8, =SS5/8, =ZUF/8)."
        ),
        "eplan_pages": "=ALG/80,=ALG/81,=SS2/8,=SS2/80,=SS5/8,=SS5/80,=ZUF/8,=ZUF/80,=ZUF/85,=ZUF/87",
        "source_doc": "Diagnóstico Integrado RC1-50P (EPLAN 14-01E422737.pdf + Referência SEW MDX61B / Siemens 3RM1)",
        "source_section": "Nota de Cobertura de Alarme F023 — Verificação de Esteiras e Drives",
    },
    {
        "equipment": "SEW MOVIDRIVE MDX61B",
        "domain": "servodrive",
        "code": "F28",
        "aliases": "F028,28,FIELDBUS TIMEOUT,PROFINET",
        "title_pt": "Timeout de comunicação Fieldbus / PROFINET",
        "description_pt": "O servodrive MDX61B perdeu comunicação cíclica PROFINET com o CLP Siemens (CPU 317-2 PN/DP ou CPU 1512SP F-1 PN) além do tempo limite configurado.",
        "remedy_pt": (
            "1. Verificar LEDs de link/atividade na placa PROFINET (DFE32B) do MDX61B e no switch de rede do quadro (=UESI/100..103).\n"
            "2. Conferir cabo RJ45/PROFINET (verde) quanto a mau contato ou dano mecânico.\n"
            "3. Verificar se o CLP principal (=SS1/70) está em STOP ou com LED BF (Bus Fault) piscando."
        ),
        "eplan_pages": "=UESI/100,=UESI/102,=UESI/102.a,=UESI/103,=SS1/70",
        "source_doc": "Referência Técnica SEW-EURODRIVE MOVIDRIVE MDX60B/61B (equipamento confirmado na BOM de 14-01E422737.pdf)",
        "source_section": "Tabela de Falhas SEW MDX61B — Código F28",
    },
    {
        "equipment": "SEW MOVIDRIVE MDX61B",
        "domain": "servodrive",
        "code": "F31",
        "aliases": "F031,31,TF,TH,SENSOR TERMICO MOTOR",
        "title_pt": "Atuação do sensor térmico do motor (TF/TH)",
        "description_pt": "Termistor/termocontato interno do servomotor (borne TF1 no MDX61B) abriu por sobreaquecimento do motor ou cabo partido.",
        "remedy_pt": (
            "1. Medir temperatura física da carcaça do servomotor e aguardar resfriamento se estiver quente.\n"
            "2. Verificar continuidade do sensor térmico nos bornes TF1/DGND do MDX61B (conector do motor =ALG/17).\n"
            "3. Investigar causa da sobrecarga térmica (freio arrastando, atrito mecânico ou excesso de partidas)."
        ),
        "eplan_pages": "=ALG/17,=SS5/20,=SS2/20..31,=SS3/20..51",
        "source_doc": "Referência Técnica SEW-EURODRIVE MOVIDRIVE MDX60B/61B (equipamento confirmado na BOM de 14-01E422737.pdf)",
        "source_section": "Tabela de Falhas SEW MDX61B — Código F31",
    },
    {
        "equipment": "SEW MOVIDRIVE MDX61B",
        "domain": "servodrive",
        "code": "F42",
        "aliases": "F042,42,LAG ERROR,ERRO SEGUIMENTO,POSICAO",
        "title_pt": "Erro de seguimento de posição (Lag Error)",
        "description_pt": "Diferença entre posição comandada e posição real lida pelo encoder excedeu a janela permitida (eixo bloqueado, acoplamento patinando ou freio preso).",
        "remedy_pt": (
            "1. Inspecionar colisão, travamento mecânico ou acoplamento/correia folgada no eixo.\n"
            "2. Confirmar liberação do freio eletromagnético (BMV5) e presença de 24V no sinal de habilitação (DI00/ST11/ST12).\n"
            "3. Conferir cabo e sinal do encoder (=ALG/17.a) e verificar se o eixo precisa de referenciamento (homing)."
        ),
        "eplan_pages": "=ALG/17.a,=SS2/20..31,=SS3/20..51,=SS5/20..71",
        "source_doc": "Referência Técnica SEW-EURODRIVE MOVIDRIVE MDX60B/61B (equipamento confirmado na BOM de 14-01E422737.pdf)",
        "source_section": "Tabela de Falhas SEW MDX61B — Código F42",
    },
    {
        "equipment": "SEW MOVIDRIVE MDX61B",
        "domain": "servodrive",
        "code": "F84",
        "aliases": "F084,84,MOTOR PROTECTION,I2T,SOBRECARGA MOTOR",
        "title_pt": "Proteção térmica calculada do motor (modelo I²t / sobrecarga)",
        "description_pt": "O modelo térmico interno do MDX61B calculou sobrecarga contínua do motor acima da corrente nominal.",
        "remedy_pt": (
            "1. Verificar esforço mecânico anormal no eixo (guias secas, rolamento travando, desalinhamento ou peça presa).\n"
            "2. Confirmar se o freio do motor abre totalmente durante o movimento.\n"
            "3. Verificar ventilação e temperatura ambiente do motor."
        ),
        "eplan_pages": "=SS2/20..31,=SS3/20..51,=SS5/20..71",
        "source_doc": "Referência Técnica SEW-EURODRIVE MOVIDRIVE MDX60B/61B (equipamento confirmado na BOM de 14-01E422737.pdf)",
        "source_section": "Tabela de Falhas SEW MDX61B — Código F84",
    },
    {
        "equipment": "SEW MOVIDRIVE MDX61B",
        "domain": "servodrive",
        "code": "U",
        "aliases": "STO,SAFE TORQUE OFF,SICHERER HALT,24V X17",
        "title_pt": "Estado 'U' — Parada Segura (STO / Sicherer Halt) ativa no MDX61B",
        "description_pt": "O display exibe 'U' (Safe Torque Off ativo): falta 24VDC na entrada de segurança X17 do servodrive — normalmente causada por porta aberta, emergência acionada ou relé de segurança desarmado.",
        "remedy_pt": (
            "1. Verificar se há emergência (Not-Halt) acionada ou porta de segurança Euchner MGB aberta (=SS1/10, =SS1/11, =SS1/16).\n"
            "2. Medir 24VDC no conector X17 do servodrive e conferir o circuito SICHERER HALT SERVOREGLER (=SS1/17, =SS3/3.a, =SS5/3.a).\n"
            "3. Confirmar rearme (Quittierung) dos relés de segurança após fechar portas."
        ),
        "eplan_pages": "=SS1/10,=SS1/11,=SS1/17,=SS3/3.a,=SS5/3.a",
        "source_doc": "Referência Técnica SEW-EURODRIVE MOVIDRIVE MDX60B/61B (equipamento confirmado na BOM de 14-01E422737.pdf)",
        "source_section": "Estados de Operação SEW MDX61B — Display 'U' (STO)",
    },

    # =========================================================================
    # 2. SIEMENS SIRIUS 3RM1 (Partidas de Motor das Esteiras — =ALG/80 e =ALG/81)
    # =========================================================================
    {
        "equipment": "Siemens SIRIUS 3RM1 (Motorstarter)",
        "domain": "motor_starter",
        "code": "3RM1-OVERLOAD",
        "aliases": "3RM1,MOTORSTARTER,OVERLOAD,SOBRECARGA,ESTEIRA,TRANSPORTADOR,BAENDER,95-96,95-98",
        "title_pt": "Disparo de sobrecarga ou falha na partida híbrida Siemens 3RM1 (esteiras/transportadores)",
        "description_pt": (
            "A partida de motor Siemens 3RM1 (0,4–2,0 A, 24VDC — usada nas esteiras =SS2/80, =SS5/80, =ZUF/80..88) sinaliza falhas via LEDs frontais "
            "e comuta o relé de falha: contato 95-98 fecha e 95-96 abre (monitorado pelo CLP em MOTORSCHUTZKONTROLLE)."
        ),
        "remedy_pt": (
            "1. Observar os LEDs do módulo 3RM1 correspondente à esteira: DEVICE (verde/vermelho), FAILURE (vermelho) e OVERLOAD (amarelo/vermelho).\n"
            "2. Conferir o estado do contato de falha 95-96 (abre em falha) e 95-98 (fecha em falha) conforme =ALG/80 e =ALG/81.\n"
            "3. Verificar se a esteira está travada mecanicamente (peça presa, rolete travado ou corrente acima do ajuste de 0,4–2,0 A no dial frontal).\n"
            "4. Verificar presença de alimentação 24VDC de comando e 400V trifásico na entrada do 3RM1; após eliminar a causa, pressionar RESET."
        ),
        "eplan_pages": "=ALG/80,=ALG/81,=SS2/8,=SS2/80,=SS5/8,=SS5/80,=ZUF/8,=ZUF/80,=ZUF/85,=ZUF/87,=ZUF/88",
        "source_doc": "14-01E422737.pdf (EPLAN Mestre — =ALG/80 p.120 e =ALG/81 p.121)",
        "source_section": "=ALG/80 e =ALG/81 — Informações Gerais Motorstarter Siemens 3RM1",
    },

    # =========================================================================
    # 3. SIEMENS SIMATIC S7-300 (CPU 317-2 PN/DP) e ET 200SP (CPU 1512SP F-1 PN)
    # =========================================================================
    {
        "equipment": "Siemens S7-300 CPU 317-2 PN/DP / ET 200SP 1512SP F-1 PN",
        "domain": "plc",
        "code": "PLC-BF",
        "aliases": "BF,BF1,BF2,BUS FAULT,PROFINET,ET200,FALHA REDE,PERDA COMUNICACAO",
        "title_pt": "Falha de barramento PROFINET / DP (LED BF piscando ou aceso no CLP)",
        "description_pt": "Um ou mais dispositivos remotos PROFINET (ilhas de válvulas Festo 10A0/20A0/30A0, módulos ET 200, servodrives SEW MDX61B, robôs DX200 ou scanner ID40) perderam comunicação com a CPU Siemens.",
        "remedy_pt": (
            "1. Identificar qual quadro/estação perdeu comunicação consultando a topologia PROFINET em =UESI/100 (SS1), =UESI/102/102.a (SS2) e =UESI/103 (SS3).\n"
            "2. Verificar se há falta de 24VDC em alguma estação remota ou ilha de válvulas (=PN/0 — cabos 10W2, 20W2, 40W2 e disjuntores em =SS1/4.a).\n"
            "3. Inspecionar LEDs de link/porta nos switches PROFINET e conectores M12/RJ45 das ilhas de válvulas e drives."
        ),
        "eplan_pages": "=SS1/70,=UESI/100,=UESI/102,=UESI/102.a,=UESI/103,=PN/0,=SS1/4.a",
        "source_doc": "Referência Técnica Siemens SIMATIC S7-300 CPU 317-2 PN/DP & ET 200SP 1512SP F-1 PN (confirmados na BOM de 14-01E422737.pdf)",
        "source_section": "Diagnóstico de LEDs BF / Rede PROFINET",
    },
    {
        "equipment": "Siemens S7-300 CPU 317-2 PN/DP / ET 200SP 1512SP F-1 PN",
        "domain": "plc",
        "code": "PLC-SF",
        "aliases": "SF,SYSTEM FAULT,ERROR,DIAG,PASSIVACAO,F-IO,FAILSAFE,CARTAO VERMELHO",
        "title_pt": "Falha de sistema / módulo I/O ou passivação Failsafe (LED SF/ERROR vermelho)",
        "description_pt": "Erro de hardware/diagnóstico em cartão de E/S (6ES7 323 / ET 200SP F-DI/F-DO), curto-circuito em sensor 24V, discrepância de canal duplo em segurança (Euchner MGB / emergência) ou CPU em STOP.",
        "remedy_pt": (
            "1. Inspecionar qual cartão de E/S nos quadros SS1/SS2/SS3/SS5/ZUF está com LED vermelho SF/DIAG aceso (=SS1/70 e seção =UESI).\n"
            "2. Se for cartão Failsafe (amarelo, 6ES7 136-6BA00 / 6DB00): verificar discrepância entre os 2 canais da porta Euchner MGB (=SS1/11, =SS1/40) ou botoeira Not-Halt (=SS1/10, =ZUF/38) e executar rearme de segurança.\n"
            "3. Verificar curto-circuito na alimentação 24VDC de sensores (fusíveis eletrônicos/disjuntores em =SS1/3 e =SS1/4.a)."
        ),
        "eplan_pages": "=SS1/70,=SS1/3,=SS1/4.a,=SS1/10,=SS1/11,=SS1/40,=ZUF/38,=UESI/1",
        "source_doc": "Referência Técnica Siemens SIMATIC S7-300 / ET 200SP Failsafe (confirmados na BOM de 14-01E422737.pdf)",
        "source_section": "Diagnóstico de LEDs SF / ERROR / Passivação F-I/O",
    },
]


# Tabela Rittal (=ALG/16 — extraída diretamente do EPLAN 14-01E422737.pdf pág. 116)
RITTAL_ALG16_FAULTS = [
    ("A1", "Porta do painel elétrico aberta (SCHALTSCHRANKTUER OFFEN)", "Verificar fechamento da porta do painel e interruptor fim de curso de porta ligado ao climatizador Rittal."),
    ("A2", "Temperatura interna do painel muito alta (SCHALTSCHRANK INNENTEMPERATUR ZU HOCH)", "Verificar filtro entupido, ventiladores do condensador/evaporador, porta aberta ou falha do compressor Rittal."),
    ("A3", "Monitoramento de filtro — filtro sujo (FILTERUEBERWACHUNG)", "Limpar ou substituir o elemento filtrante de ar do climatizador Rittal SK."),
    ("A4", "Temperatura ambiente fora da faixa permitida (UMGEBUNGSTEMPERATUR)", "Verificar temperatura ambiente do galpão/teto do painel e obstrução da saída de ar quente."),
    ("A5", "Alarme de congelamento / gelo no evaporador (VEREISUNG)", "Verificar fluxo de ar interno, filtro de entrada e sensor de temperatura do evaporador; aguardar degelo."),
    ("A6", "Pressostato de alta pressão / sobrecarga compressor (HOCHDRUCK / KOMPRESSOR)", "Limpar condensador obstruído, verificar ventilador externo e corrente do compressor."),
    ("A7", "Falha no condensador / ventilador do condensador (VERFLUESSIGER)", "Verificar limpeza do condensador e funcionamento do ventilador externo."),
    ("A8", "Alarme de nível de condensado / bandeja cheia (KONDENSATWARNUNG)", "Inspecionar dreno de condensado obstruído ou bomba/evaporador de condensado."),
    ("A9", "Falha no sensor de temperatura interna (FUEHLER INNENTEMPERATUR)", "Testar continuidade/resistência do sensor NTC interno no controlador e-Comfortcontroller."),
    ("A10", "Falha no sensor de temperatura de congelamento (FUEHLER VEREISUNG)", "Verificar conexão e resistência do sensor de degelo/evaporador."),
    ("A11", "Falha no sensor do condensador (FUEHLER VERFLUESSIGER)", "Verificar conexão e resistência do sensor do condensador."),
    ("A12", "Falha no sensor de temperatura ambiente (FUEHLER UMGEBUNG)", "Verificar conexão e resistência do sensor de temperatura ambiente."),
    ("A13", "Falha no ventilador interno / evaporador (LUEFTER INNEN)", "Verificar alimentação, bloqueio mecânico ou capacitor do ventilador interno."),
    ("A14", "Falha no ventilador externo / condensador (LUEFTER AUSSEN)", "Verificar alimentação, bloqueio mecânico ou capacitor do ventilador externo."),
    ("A15", "Sobrecarga térmica do compressor (KOMPRESSORSCHUTZ)", "Aguardar resfriamento, verificar condensador sujo, tensão de alimentação e relé térmico do compressor."),
    ("A16", "Falha de alimentação / tensão fora da faixa (SPANNUNGSVERSORGUNG)", "Medir tensão nos bornes de entrada do climatizador (=SS1/2, =SS2/2, =SS3/2 ou =SS5/2) e disjuntor correspondente."),
    ("A17", "Falha de fase / rotação (PHASENFEHLER)", "Verificar sequência e presença das fases de alimentação do climatizador."),
    ("A18", "Erro de EPROM / controlador interno (EPROM / STEUERUNG)", "Reiniciar alimentação do climatizador; se persistir, substituir placa e-Comfortcontroller."),
    ("A19", "Alarme coletivo / comunicação (SAMMELSTOERUNG / KOMMUNIKATION)", "Verificar cabo de controle/interface e parâmetros do controlador conforme Rittal Dachklima DE.pdf."),
]
