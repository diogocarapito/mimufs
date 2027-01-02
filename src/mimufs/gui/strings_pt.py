"""Every user-visible string of the GUI, in PT-PT (CLAUDE.md rule 6, TECH_SPECS §14.4).

Widgets import constants from here and never hold literal UI text, so a translation catalogue
can be added later without touching them. Report instructions live in the report YAML.
"""

from __future__ import annotations

APP_NAME = "mimufs"

# Title bar
NO_PROJECT = "Nenhum projeto aberto"
THEME_TO_LIGHT = "Mudar para o tema claro"
THEME_TO_DARK = "Mudar para o tema escuro"
SETTINGS_SOON = "Definições (disponível em breve)"
UPDATE_AVAILABLE = "Descarregar atualização"
UPDATE_AVAILABLE_TOOLTIP = (
    "Está disponível a versão {latest} (tem a {current}).\n"
    "A transferência abre no navegador; os seus projetos não são alterados."
)
UPDATE_WHATS_NEW = "Novidades da {latest}"
UPDATE_WHATS_NEW_TOOLTIP = "Abre a página de novidades em mimufs.com"


# Home (no project open)
HOME_KICKER = "MIMUFS · V{version}"
HOME_TITLE = "Projetos"
HOME_SUBTITLE = "Processamento dos dados do MIM@UF e do SClínico, inteiramente neste computador."
OPEN_PROJECT = "Abrir projeto…"
NEW_PROJECT = "+ Novo projeto"
COMING_SOON = "Disponível na próxima versão de teste."
RECENT_PROJECTS = "PROJETOS RECENTES"
NO_RECENT_PROJECTS = "Ainda não há projetos. Crie o primeiro com “+ Novo projeto”."

# Update dialog
UPDATE_TITLE = "Nova versão disponível"
UPDATE_BODY = "Está disponível a versão {latest} do mimufs. Tem instalada a versão {current}."
UPDATE_RELEASED = "Publicada em {date}."
UPDATE_UNSUPPORTED = "Esta versão já não é suportada. Atualize antes de continuar a trabalhar."
UPDATE_NOTES = "Novidades"
UPDATE_HOWTO = (
    "A transferência abre no navegador. Instale a nova versão como da primeira vez: os seus "
    "projetos, dicionários e definições ficam como estão."
)
UPDATE_CHANGELOG = "Ver todas as novidades no site"
UPDATE_DOWNLOAD = "Descarregar"
UPDATE_LATER = "Lembrar mais tarde"
UPDATE_IGNORE = "Ignorar esta versão"

# Status (icon + colour + label, never colour alone: CLAUDE.md rule 7)
STATUS_VALID = "Válido"
STATUS_WARNING = "Incompleto"
STATUS_ERROR = "Erro"
STATUS_PENDING = "Por importar"
STATUS_SKIPPED = "Dispensado"
STATUS_LOCKED = "Bloqueado"
STATUS_ACKNOWLEDGED = "Confirmado"
SEVERITY_WARNING = "Aviso"
SEVERITY_ERROR = "Erro"
COUNTS_FOOTER = "{ok} ok · {warn} aviso · {err} erro · {pending} falta"

# Home: recent projects and dictionaries
RECENT_PROGRESS = "Passo 02 · {done}/{total} relatórios"
RECENT_OPENED = "Aberto {when}"
RECENT_MISSING = "Projeto não encontrado"
RECENT_REMOVE = "Remover da lista"
RECENT_REMOVE_TOOLTIP = "Remover projeto"

# Remove-project confirmation ({trash}: TRASH_NAME or TRASH_NAME_WINDOWS)
TRASH_NAME = "Lixo"
TRASH_NAME_WINDOWS = "Reciclagem"
REMOVE_PROJECT_TITLE = "Remover projeto"
REMOVE_PROJECT_BODY = "Remover «{name}» da lista de projetos recentes?"
REMOVE_PROJECT_KEEP_NOTE = (
    "Os ficheiros ficam no disco e pode voltar a abri-lo com “Abrir projeto…”."
)
REMOVE_PROJECT_MISSING = "O ficheiro do projeto já não existe: o projeto só sai da lista."
REMOVE_PROJECT_TRASH = "Mover também os ficheiros do projeto para o {trash}"
REMOVE_PROJECT_TRASH_NOTE = (
    "Vão para o {trash}: {files}. Pode recuperá-los de lá enquanto não o esvaziar."
)
REMOVE_PROJECT_SHARED_NOTE = (
    "Há outro projeto nesta pasta, por isso as pastas raw/, exports/ e logs/ ficam."
)
REMOVE_PROJECT_CONFIRM_TRASH = "Mover para o {trash}"
REMOVE_PROJECT_FAILED = "Não foi possível remover o projeto"
REMOVE_PROJECT_FAILED_BODY = (
    "Não foi possível mover para o {trash}: {files}. O projeto continua na lista."
)
DICTIONARIES = "DICIONÁRIOS"
DICT_TITLES = {
    "medicamentos": "Medicamentos",
    "icpc2": "ICPC-2 (v4.4 PT)",
    "indicadores": "Indicadores",
}
DICT_UNITS = {"medicamentos": "termos", "icpc2": "códigos", "indicadores": "intervalos"}
DICT_EDITABLE = "editável"
DICT_EDITED = "editado"
MANAGE_DICTIONARIES = "Gerir dicionários"
OPEN_PROJECT_FILTER = "Projetos do mimufs (*.mimufs)"
OPEN_PROJECT_TITLE = "Abrir projeto"
OPEN_FAILED = "Não foi possível abrir o projeto"

# New project dialog (PRD §6.2)
NEW_PROJECT_TITLE = "Novo projeto"
NEW_PROJECT_SUBTITLE = (
    "Preencha os dados do projeto: pode alterá-los depois. Depois de criar, o mimufs abre o "
    "passo 02 Extração & Importação."
)
NEW_PROJECT_SCRATCH_SUBTITLE = (
    "Só precisa da unidade e do período: com eles, o tutorial de cada relatório indica os "
    "filtros a usar no MIM@UF. O médico orientador e o resto preenchem-se depois, em 01 Projeto."
)
NEW_PROJECT_FOLDER_SUBTITLE = (
    "Confirme os dados encontrados nos ficheiros. Ao criar, o mimufs importa a pasta e abre "
    "«Rever e continuar»."
)
# Start of a new project: from scratch, or from a folder of exports (PRD §6.2)
START_TITLE = "Como quer começar?"
START_BODY = "Escolha se ainda vai extrair os relatórios ou se já os tem numa pasta."
START_SCRATCH = "Começar do zero"
START_SCRATCH_BODY = (
    "Ainda não extraiu os relatórios. Indique a unidade e o período, e o mimufs guia-o pelo "
    "MIM@UF, um relatório de cada vez."
)
START_FOLDER = "Abrir pasta com extrações"
START_FOLDER_BODY = (
    "Já tem os ficheiros exportados numa pasta (pode ter subpastas e .zip/.7z). O mimufs "
    "descobre a unidade, o médico orientador, o médico e as datas, e importa tudo."
)
START_FOLDER_DIALOG = "Escolha a pasta com as extrações"
DISCOVER_BUSY = "A ler os ficheiros da pasta…"
DISCOVER_TITLE = "A ler a pasta com as extrações"
DISCOVER_BODY = (
    "O mimufs lê o cabeçalho de cada ficheiro de «{folder}» para preencher o formulário. "
    "Nada é importado nem gravado até carregar em «Criar projeto»."
)
DISCOVER_FILE = "A ler {name}…"
DISCOVER_CANCELLING = "A cancelar…"
DISCOVER_NONE = "Nenhuma exportação do MIM@UF encontrada"
DISCOVER_NONE_BODY = (
    "A pasta «{folder}» não tem exportações do MIM@UF que o mimufs reconheça. Preencha os dados "
    "do projeto à mão."
)
DISCOVER_FAILED = "Não foi possível ler a pasta"
DISCOVER_SUMMARY = "{n} ficheiro(s) do MIM@UF de {reports} relatório(s) em «{folder}»."
DISCOVER_OTHERS = "Mais {n} ficheiro(s) (PDF de consultas, .zip ou .7z), lidos ao importar."
DISCOVER_UNREADABLE = "{n} ficheiro(s) que não são exportações reconhecidas: serão recusados."
DISCOVER_UNUSED = (
    "{n} exportação(ões) de relatórios que o mimufs ainda não usa: serão recusadas ao importar."
)
DISCOVER_IMPORT_NOTE = "Todos são importados quando criar o projeto."
FOUND_IN_FILES = "Encontrado nos ficheiros."
NOT_FOUND_IN_FILES = "Não encontrado nos ficheiros: preencha à mão."
FROM_SETTINGS = "Não encontrado nos ficheiros: preenchido a partir das Definições."
FIELD_UNIT = "Unidade *"
FIELD_UNIT_HELP = (
    "Exatamente como aparece no MIM@UF (filtro «Unidade Funcional»). Pode juntar mais 2 "
    "unidades: cada uma precisa das suas extrações, e os dados ficam juntos com a coluna "
    "«Unidade»."
)
FIELD_UNIT_REQUIRED = "Indique a unidade."
UNIT_ADD = "+ Acrescentar unidade"
UNIT_INCLUDE = "Incluir na análise"
FIELD_DOCTOR = "Médico *"
FIELD_DOCTOR_HELP = "Quem faz o projeto. Pré-preenchido a partir das Definições."
FIELD_DOCTOR_REQUIRED = "Indique o médico."
FIELD_ORIENTADOR = "Médico orientador *"
FIELD_ORIENTADOR_HELP = (
    "Como aparece no MIM@UF (por exemplo «NOME: M 00000»). O primeiro é o principal e tem de "
    "constar da lista de médicos de família (Inscritos › Utente). Pode juntar mais 2."
)
FIELD_ORIENTADOR_REQUIRED = "Indique o médico orientador."
ORIENTADOR_ADD = "+ Acrescentar orientador"
ORIENTADOR_INCLUDE = "Incluir na análise de lista"
MEMBER_MAIN = "Principal"
MEMBER_REMOVE = "Remover"
FIELD_DESCRIPTION = "Descrição"
FIELD_PERIOD = "Período *"
FIELD_PERIOD_HELP = (
    "Do primeiro ao último dia que o projeto abrange. Se houve uma interrupção (por exemplo, "
    "uma licença), acrescente outro período."
)
PERIOD_FROM = "De"
PERIOD_TO = "a"
ADD_PERIOD = "+ Acrescentar período (interrupção)"
REMOVE_PERIOD = "Remover este período"
FIELD_FOLDER = "Pasta do projeto"
CHOOSE_FOLDER = "Escolher…"
FOLDER_WARNING = "A pasta vai conter dados clínicos identificáveis. Guarde-a só num disco cifrado."
CANCEL = "Cancelar"
CREATE_PROJECT = "Criar projeto ›"
CREATE_FAILED = "Não foi possível criar o projeto"

# Project view: phases and navigation
# The step bar: each phase shows icon + colour + one of these labels (CLAUDE.md rule 7)
PHASE_STATE = {
    "ok": "Concluído",
    "warn": "Incompleto",
    "err": "Com erros",
    "pend": "Por fazer",
    "locked": "Bloqueado",
}
PHASE_STEPS_TITLE = "Passos do projeto"
PHASES = (
    ("01", "Projeto"),
    ("02", "Extração & Importação"),
    ("03", "Agregação"),
    ("04", "Qualidade dos dados"),
    ("05", "Cálculos"),
    ("06", "Tabelas & Exportação"),
)
#: the phase with one sub-step per report (its last sub-step is the gate), and the last phase
IMPORT_PHASE, LAST_PHASE = "02", "06"
PHASE_SUBSTEPS = {
    "01": ("Dados do projeto",),
    # "Saídas da lista" is on hold (PRD §6.4): it needs the January P01.01.L01 extraction
    "03": ("Construir dataset", "Tipos de consulta"),
    "04": ("Regras de qualidade",),
    "05": ("LDL (Friedewald)", "SCORE2", "DRC (TFG e albuminúria)", "IMC"),
    "06": ("Tabelas e exportação",),
}
GROUP_ORDER = (
    "Consultas", "Inscritos", "Indicadores", "Problemas", "Doenças", "Medicação & MCDT",
    "Biometrias",
)  # fmt: skip
GATE = "Rever e continuar"
PREVIOUS = "‹ Anterior"
NEXT = "Seguinte ›"
SUBSTEP_OF = "Sub-passo {n} de {total}"
PHASE_LOCKED_TITLE = "Este passo ainda não está disponível"
# phase 03 before the gate passes; phases 04–06 are not built yet
PHASE_LOCKED_AGGREGATE = (
    "Termine «Rever e continuar» no passo 02: o dataset só pode ser construído quando todos os "
    "relatórios obrigatórios estiverem válidos, ou com os avisos confirmados."
)
PHASE_LOCKED_SOON = "Este passo chega numa próxima versão do mimufs."
PHASE_LOCKED_REASONS = "O QUE FALTA"

# Phase 03 Agregação (PRD §6.4)
AGG_TITLE = "Construir dataset"
AGG_BODY = (
    "Junta os relatórios importados num único dataset, guardado no ficheiro do projeto. "
    "Os ficheiros originais não são alterados."
)
AGG_WHAT = "O QUE VAI SER CONSTRUÍDO"
AGG_WHAT_ITEMS = (
    (
        "Utentes",
        "Uma linha por utente, com os dados demográficos; uma coluna 1/0 por cada código ICPC "
        "presente; uma coluna por Grupo Farmacoterapêutico N3 com os nomes dos medicamentos; "
        "biometrias e MCDT com o valor e a data do registo.",
    ),
    (
        "Tabelas de eventos",
        "Problemas, novos problemas, prescrições, MCDT e consultas, um registo por linha.",
    ),
    (
        "Tabelas agregadas",
        "Indicadores, Top ICPC, Famílias, Novos diagnósticos por ICPC e Episódios.",
    ),
)
AGG_WHAT_NOTE = (
    "Também verifica a junção dos relatórios: utentes identificados pelo número de utente ou "
    "pelo NOP, utentes que faltam na lista de inscritos e números repetidos."
)
AGG_BUILD = "Construir dataset"
AGG_REBUILD = "Reconstruir"
AGG_BUSY = "A construir o dataset…"
AGG_CANCELLING = "A cancelar…"
AGG_CANCELLED = "Construção cancelada. O dataset anterior, se existia, fica como estava."
AGG_FAILED = "Não foi possível construir o dataset"
AGG_FAILED_BODY = "Ocorreu um erro ({error}). O dataset anterior, se existia, fica como estava."
AGG_BUILT_AT = "Construído em {date} às {time}"
AGG_STALE = (
    "Os ficheiros importados mudaram desde a construção: reconstrua o dataset para os incluir."
)
AGG_STALE_SHORT = "desatualizado"
AGG_TABLES = "TABELAS CONSTRUÍDAS · {n}"
AGG_TABLES_HINT = "Selecione uma tabela para ver as primeiras linhas."
AGG_COL_TABLE = "Tabela"
AGG_COL_KIND = "Tipo"
AGG_COL_ROWS = "Linhas"
AGG_COL_COLS = "Colunas"
AGG_KINDS = {
    "patients": "Utentes",
    "event": "Eventos",
    "aggregate": "Agregada",
    "dictionary": "Dicionário",
}
AGG_PREVIEW = "PRÉ-VISUALIZAÇÃO · {title}"
AGG_SUMMARY = "RESUMO DO DATASET"
AGG_SUMMARY_PATIENTS = "Utentes: {rows} linhas · {cols} colunas"
AGG_COL_GROUP = "Grupo de colunas"
AGG_COL_MISSING = "% em falta"
AGG_GROUPS = {
    "dem": "Demografia",
    "mf": "Médico de família",
    "icpc": "Problemas (ICPC)",
    "icpcnovo": "Novos problemas (ICPC)",
    "lab": "Análises",
    "bio": "Biometrias",
    "med": "Medicação",
    "mcdt": "MCDT",
    "cons": "Consultas",
    "risco": "Risco",
    "calc": "Cálculos",
}
AGG_DIAGNOSTICS = "DIAGNÓSTICO DA JUNÇÃO"
AGG_DIAGNOSTICS_OK = "Sem problemas na junção dos relatórios."
AGG_EXPORT = "Exportar para Excel…"
AGG_EXPORT_NAMES = "Incluir nomes dos utentes"
AGG_EXPORT_NAMES_HELP = (
    "Desligado, o ficheiro leva o número de utente mas não os nomes. Ligue só se precisar "
    "deles, e guarde o ficheiro num disco cifrado."
)
AGG_EXPORT_BUSY = "A exportar para Excel…"
AGG_EXPORTED = "Exportado para {path}"
AGG_EXPORT_FAILED = "Não foi possível exportar"
AGG_EXPORT_FAILED_BODY = "Ocorreu um erro ({error}). Nenhum ficheiro foi alterado."
AGG_SHOW_IN_FOLDER = "Mostrar na pasta"
AGG_NO_APPOINTMENTS_BEFORE = (
    "Sem a Lista de consultas (SClínico): o dataset vai incluir todos os utentes, mas não as "
    "consultas (a tabela «Consultas», o nº e a data da última consulta por utente)."
)
AGG_NO_APPOINTMENTS = (
    "Sem a Lista de consultas (SClínico): o dataset inclui todos os utentes, mas não as "
    "consultas (a tabela «Consultas», o nº e a data da última consulta por utente). Importe-a em "
    "«02 Extração e importação» e reconstrua o dataset para as obter."
)
AGG_DEV_SHOW = "Opções de programador ▸"
AGG_DEV_HIDE = "Opções de programador ▾"
AGG_DEV_BODY = (
    "Para analisar o dataset noutro programa (R, Python, Stata…). «Exportar .csv» grava um "
    "ficheiro por tabela (UTF-8, separado por vírgulas, decimais com ponto, datas AAAA-MM-DD) "
    "na pasta agregacao_csv dentro da pasta que escolher; «Exportar .xlsx» grava o livro Excel "
    "onde escolher. Os nomes dos utentes só são incluídos se marcar «Incluir nomes dos utentes»."
)
AGG_DEV_CSV = "Exportar .csv…"
AGG_DEV_XLSX = "Exportar .xlsx…"
AGG_DEV_CSV_BUSY = "A exportar para .csv…"
AGG_DEV_CSV_DIALOG = "Escolher a pasta para os ficheiros .csv"
AGG_DEV_XLSX_DIALOG = "Guardar o dataset como .xlsx"
AGG_DEV_XLSX_FILTER = "Livro Excel (*.xlsx)"
AGG_TYPES_TITLE = "Tipos de consulta"
AGG_TYPES_BODY = (
    "Aqui vai poder agrupar os tipos de consulta do SClínico nas suas próprias categorias "
    "(por exemplo «Presencial», «Não presencial», «Domicílio»), para contar as consultas de "
    "cada utente por categoria."
)
AGG_TYPES_SOON = "Disponível numa próxima versão do mimufs. Não impede os passos seguintes."
AGG_PREVIEW_FAILED = "Não foi possível ler esta tabela ({error})."

# Phase 01 page
PROJECT_PAGE_TITLE = "Dados do projeto"
PROJECT_PAGE_BODY = (
    "Alterar as unidades, o médico orientador ou o período repete as verificações de «02 "
    "Extração e importação» em todos os ficheiros importados."
)
SAVE = "Guardar"
SAVED = "Guardado."
SAVED_RECHECKED = (
    "Guardado. Verificações de «02 Extração e importação» repetidas em {n} relatório{s}: "
    "confirme-as antes de continuar."
)
RECHECK_BUSY = "A repetir as verificações de «02 Extração e importação»…"
RECHECK_REPORT = "A verificar {name}…"
ADVANCED_SHOW = "Definições avançadas ▸"
ADVANCED_HIDE = "Definições avançadas ▾"
ADVANCED_BODY = (
    "Quanto os meses de cada relatório se podem afastar do período do projeto, e quantos "
    "bastam, para se ajustar à situação deste projeto. Ao guardar, as verificações de "
    "«02 Extração e importação» são repetidas."
)
COVERAGE_REPORT = "{title} · {code}"
COVERAGE_MONTHS = " meses"
COVERAGE_BEFORE = "Meses antes do início aceites"
COVERAGE_BEFORE_HELP = (
    "Cada um conta pelo mesmo mês do período, um ano depois (Nov 2025 por Nov 2026): os "
    "ficheiros podem começar antes do período."
)
COVERAGE_OPTIONAL = "Últimos meses do período não obrigatórios"
COVERAGE_OPTIONAL_HELP = (
    "Os meses mais recentes muitas vezes ainda não estão publicados: os ficheiros podem acabar "
    "antes do fim do período."
)
COVERAGE_AFTER = "Meses depois do fim aceites, com aviso"
COVERAGE_AFTER_HELP = (
    "Cada um conta pelo mesmo mês do período, um ano antes. O aviso permite continuar "
    "(«Continuar mesmo assim»)."
)
COVERAGE_MIN = "Meses que bastam"
COVERAGE_MIN_HELP = (
    "Com pelo menos estes meses do período (de cada ano, num relatório anual) o relatório fica "
    "completo; os meses sem dados são indicados, mas não impedem de continuar."
)
COVERAGE_MIN_ALL = "todos os meses"
COVERAGE_RESET = "Repor predefinições"
SAVE_WHILE_BUSY = "Espere que a importação ou a construção do dataset termine e guarde de novo."
PROJECT_FOLDER = "Pasta: {path}"

# Report page
REPORT_CODE_LINE = "{code} · {source} · nível {level}"
REQUIRED_SLOTS = "EXTRAÇÕES NECESSÁRIAS · {filled}/{total}"
OPTIONAL_SLOTS = "EXTRAÇÕES OPCIONAIS"
SLOT_OPTIONAL = "Opcional"
HOW_TO_EXTRACT = "COMO EXTRAIR DO MIM@UF"
HOW_TO_EXTRACT_SCLINICO = "COMO EXPORTAR DO SCLÍNICO"
ICPC_HELPER = "CÓDIGOS ICPC PARA COLAR NO MIM@UF"
ICPC_BATCH = "Lote {n} · {first} → {last} · {count} códigos"
COPY_CODES = "Copiar códigos"
COPIED = "Copiado ✓"
DROP_BUSY = "A importar {name}…"
IMPORT_BUSY = "A importar os ficheiros…"
IMPORT_CANCELLING = "A cancelar… o ficheiro em curso termina primeiro."
IMPORT_CANCELLED = (
    "Importação cancelada: os {n} ficheiro(s) já importados ficam no projeto. Importe só os "
    "restantes em «Importar tudo» (os que já lá estão contariam em duplicado)."
)
IMPORT_BUTTON = "Importar…"
IMPORT_DIALOG = "Importar ficheiros"
IMPORT_FILTER = (
    "Exportações do MIM@UF, lista de consultas e arquivos (*.xls *.xlsx *.pdf *.csv *.zip *.7z)"
    ";;Todos os ficheiros (*)"
)
SIDEBAR_DROP_TITLE = "Importar tudo"
SIDEBAR_DROP_SUBTITLE = (
    "Exportações do MIM@UF, o PDF de consultas do SClínico, pastas, .zip ou .7z: "
    "cada ficheiro vai para o seu relatório."
)
IMPORT_HINT = (
    "Para importar, largue os ficheiros em «Importar tudo», à esquerda: o mimufs reconhece o "
    "relatório e a extração pelo conteúdo de cada ficheiro, e confirma que o cabeçalho está "
    "completo (nome, filtro, páginas e colunas)."
)
NOT_IMPORTED_YET = (
    "Ainda não há ficheiros deste relatório. Siga os passos abaixo e largue os ficheiros "
    "exportados em «Importar tudo», à esquerda: o mimufs reconhece o relatório e a extração "
    "pelo conteúdo de cada ficheiro."
)
SHOW_HOW = "Como extrair ▸"
HIDE_HOW = "Como extrair ▾"
FILES_WITH_ERRORS = (
    "{n} ficheiro(s) com erros: corrija-os (exporte de novo) ou remova-os para poder continuar."
)
REFUSED_HEADER = "RECUSADOS NA ÚLTIMA IMPORTAÇÃO · {n}"
REFUSED_NOTE = "Estes ficheiros não foram guardados no projeto."
MISSING_HEADER = "EXTRAÇÕES EM FALTA"
MISSING_WHY = (
    "Pode avançar sem elas: extrações em falta não bloqueiam o passo seguinte. Ainda assim, "
    "recomendamos o relatório completo: os meses, lotes ou dados em falta ficam vazios no "
    "dataset, e as contagens, médias e indicadores calculados a partir dele ficam subestimados, "
    "sem nada nas tabelas finais que o assinale."
)
REPORT_ISSUES = "AVISOS DO RELATÓRIO"
ACK_NOTE = "Estes avisos não impedem o uso dos dados, mas têm de ser confirmados para continuar."
ACK_NOTE_NOTICE = (
    "Estes avisos não impedem de continuar; «Continuar mesmo assim» aceita o ficheiro como está "
    "e dá o relatório por concluído."
)
EXPECTED_METADATA = "O FICHEIRO EXPORTADO DEVE TER"
EXPECTED_TITLE = "Nome do relatório (1.ª linha)"
EXPECTED_FILTER = "Filtro do relatório (os parâmetros pedidos)"
EXPECTED_PAGES = "Páginas"
EXPECTED_NO_PAGES = "Sem secção «Páginas»."
EXPECTED_COLUMNS = "Colunas (por qualquer ordem)"
EXPECTED_UNTITLED = "sem título: {name}"
EXPECTED_NOTE = (
    "Ao importar, o mimufs confirma cada um destes pontos. Não edite o ficheiro depois de o "
    "exportar."
)

# Password for an encrypted .zip/.7z
PASSWORD_TITLE = "Arquivo protegido"
PASSWORD_BODY = "«{name}» está protegido por palavra-passe. Escreva-a para abrir o arquivo."
PASSWORD_FIELD = "Palavra-passe"
PASSWORD_SHOW = "Mostrar"
PASSWORD_WRONG = "Palavra-passe errada. Tente de novo."
PASSWORD_NOTE = "A palavra-passe só serve para abrir o arquivo agora: o mimufs não a guarda."
PASSWORD_OPEN = "Abrir"
PASSWORD_SKIP = "Ignorar este arquivo"
FILES_HEADER = "FICHEIROS IMPORTADOS · {n}"
FILE_LINE = "{slots} · {rows} linhas"
EXTRACT_PER_UNIT = "Repita estas extrações para cada unidade do projeto: {units}."
REMOVE_FILE = "Remover"
REMOVE_CONFIRM = "Remover «{name}» do projeto? A cópia original fica guardada na pasta raw/."
OPTIONAL_REPORT = "Relatório opcional."
NOT_AVAILABLE = (
    "A leitura deste ficheiro chega numa próxima versão do mimufs. Por agora não bloqueia "
    "o passo «Rever e continuar»."
)
SKIP_REPORT = "Dispensar este relatório"
UNSKIP_REPORT = "Retomar este relatório"
SOURCE_MIMUF = "MIM@UF"
SOURCE_SCLINICO = "SClínico"
LEVELS = {
    "patient": "Utente",
    "patient_event": "Utente (eventos)",
    "doctor": "Médico",
    "unit": "Unidade",
    "family": "Família",
}

# Metadata pane and log
METADATA = "METADADOS"
TAB_METADATA = "Metadados"
TABLE_SIZE = "{rows} linhas · {cols} colunas"
TABLE_PREVIEW = "Primeiras {shown} de {rows} linhas · {cols} colunas"
SHOW_ALL_ROWS = "Mostrar as {n} linhas"
SHOW_FILE = "Ver ficheiro ▸"
HIDE_FILE = "Ocultar ficheiro ▾"
FILE_HEADER_BLOCK = "CABEÇALHO DO RELATÓRIO"
FILE_HEADER_NOTE = "Como no ficheiro exportado. A cópia original fica na pasta raw/ do projeto."
FILE_TABLE = "TABELA DE DADOS"
FILE_FOOTER = "Rodapé retirado na importação: {rows}"
COPY_SUMMARY = "copiar resumo"
ACKNOWLEDGE = "Continuar mesmo assim"
ACKNOWLEDGE_DONE = "Avisos confirmados. Pode continuar."
USE_DOCTOR = "Usar «{name}»"
LOG_TITLE = "REGISTO DE VALIDAÇÃO"
LOG_SUMMARY = "{files} ficheiros · {seconds} s"

# Gate (PRD §6.1)
GATE_TITLE = "Rever e continuar"
GATE_BODY = (
    "Todos os relatórios obrigatórios têm de estar válidos, ou com os avisos confirmados. "
    "Os relatórios opcionais podem ser dispensados."
)
GATE_READY = "Tudo pronto: pode avançar para a Agregação."
GATE_BLOCKED = "Ainda falta: {n} relatório(s)."
COL_REPORT = "Relatório"
COL_CODE = "Código"
COL_STATUS = "Estado"
COL_SLOTS = "Extrações"
COL_REQUIRED = "Obrigatório"
YES = "sim"
NO = "não"

# Settings (PRD §7.3)
SETTINGS_TITLE = "Definições"
SETTINGS_DOCTOR = "Médico (como aparece no MIM@UF)"
SETTINGS_DOCTOR_HELP = "Usado para pré-preencher os novos projetos."
SETTINGS_THEME = "Tema"
THEME_SYSTEM = "Seguir o sistema"
THEME_DARK = "Escuro"
THEME_LIGHT = "Claro"
SETTINGS_UPDATES = "Procurar novas versões ao abrir (uma vez por dia)"
CHECK_NOW = "Verificar agora"
UPDATE_NONE = "Tem a versão mais recente."
UPDATE_FAILED = "Não foi possível verificar (sem ligação?)."
UPDATE_CHECKING = "A verificar…"
ABOUT = "Sobre"
ABOUT_TEXT = (
    "mimufs {version} · software livre (GPL-3.0).\n"
    "Nenhum dado sai deste computador. A única ligação à internet é o pedido "
    "GET https://mimufs.com/version.json, com o cabeçalho «User-Agent: mimufs/{version}», "
    "que pode desligar acima."
)
CLOSE = "Fechar"
SETTINGS_ENABLED = "Definições"

# Dictionary manager (PRD §7.5)
DICT_MANAGER_TITLE = "Dicionários"
DICT_SEARCH = "Procurar…"
DICT_ADD = "Adicionar"
DICT_DELETE = "Apagar selecionados"
DICT_SAVE = "Guardar alterações"
DICT_IMPORT = "Importar CSV…"
DICT_EXPORT = "Exportar CSV…"
DICT_RESET = "Repor original"
DICT_RESET_CONFIRM = "Repor o dicionário de medicamentos original? As suas edições serão apagadas."
DICT_READONLY = "Só leitura. Atualizado com as novas versões do mimufs."
DICT_SAVED = "Dicionário guardado ({n} termos)."
DICT_ROWS = "{shown} de {total} linhas"
