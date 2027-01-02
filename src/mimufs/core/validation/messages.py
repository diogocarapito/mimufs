"""PT-PT texts of every validation issue: what is wrong, and how to fix it (PRD §6.3.2).

These live in ``core`` (not ``gui/strings_pt.py``) because the checks that produce them must not
import Qt (CLAUDE.md rule 3); the GUI only displays them. Every message answers *what*; the
``location`` field of the issue answers *where*; the fix hint answers *how to fix it*.
"""

from __future__ import annotations

from collections.abc import Iterable

MONTHS_PT = ("Jan", "Fev", "Mar", "Abr", "Mai", "Jun", "Jul", "Ago", "Set", "Out", "Nov", "Dez")

#: Tooltip of an any_month slot (indicator reports): which months it accepts.
#: the two files of a report split by a doctor page (``MonthsSlots.scope_page``)
SCOPE_LABELS = {"unidade": "Unidade", "orientador": "Médico orientador"}
SCOPE_DETAIL = {"unidade": "{page} = Total", "orientador": "{page} = o médico orientador"}
ANY_MONTH_DETAIL = "Qualquer mês de {first} a {last}; de preferência {preferred}."

#: key -> (message, fix hint). Placeholders are filled with str.format.
TEMPLATES: dict[str, tuple[str, str | None]] = {
    # V01 — readable MIM@UF export
    "V01.not_excel": (
        "O ficheiro não é um Excel verdadeiro (por exemplo, uma página web guardada como .xls).",
        "Exporte novamente do MIM@UF para Excel e largue o ficheiro que o MIM@UF gerou.",
    ),
    "V01.corrupt": (
        "O ficheiro Excel está danificado ou incompleto.",
        "Exporte novamente do MIM@UF e largue o novo ficheiro.",
    ),
    "V01.no_header": (
        "O ficheiro não tem o cabeçalho de um relatório do MIM@UF "
        "(título e «Filtro do relatório»).",
        "Largue o ficheiro tal como o MIM@UF o exportou, sem o abrir e guardar no Excel.",
    ),
    "V01.unsupported": (
        "Este tipo de ficheiro ainda não é suportado ({what}).",
        "{hint}",
    ),
    "V01.pdf_unreadable": (
        "Não foi possível ler a tabela deste PDF.",
        "Confirme que é a «Lista de consultas realizadas» exportada do SClínico, sem alterações. "
        "Em alternativa, use um CSV com as colunas Data, Utente e Tipo de consulta.",
    ),
    "V01.pdf_no_table": (
        "O PDF não tem a tabela da lista de consultas (11 colunas: Data, Hora, Tipo de consulta…).",
        "Exporte a «Lista de consultas realizadas» do SClínico e largue esse PDF.",
    ),
    "V01.java": (
        "O leitor de PDF (Java) não arrancou neste computador.",
        "Pode ser bloqueado pelo antivírus. Em alternativa, use um CSV com as colunas Data, "
        "Utente e Tipo de consulta.",
    ),
    "V01.appointments_csv": (
        "O CSV da lista de consultas não tem as colunas necessárias ({detail}).",
        "O CSV precisa, pelo menos, das colunas Data, Utente e Tipo de consulta.",
    ),
    "V01.archive_password": (
        "O arquivo está protegido por palavra-passe e não foi indicada nenhuma.",
        "Largue o arquivo de novo e escreva a palavra-passe quando o mimufs a pedir.",
    ),
    "V01.archive_wrong_password": (
        "A palavra-passe não abre este arquivo.",
        "Largue o arquivo de novo e confirme a palavra-passe (maiúsculas e minúsculas contam).",
    ),
    "V01.archive_corrupt": (
        "O arquivo (.zip ou .7z) está danificado ou incompleto.",
        "Crie o arquivo de novo, ou largue diretamente os ficheiros ou a pasta.",
    ),
    "V01.archive_too_big": (
        "O arquivo é demasiado grande para importar (mais de 2 GB depois de aberto).",
        "Abra-o no computador e largue apenas os ficheiros do MIM@UF.",
    ),
    "V01.archive_empty": (
        "O arquivo não tem ficheiros para importar.",
        "Confirme que juntou as exportações do MIM@UF ao arquivo.",
    ),
    "V01.archive_nested": (
        "O arquivo tem demasiados arquivos uns dentro dos outros.",
        "Abra-o no computador e largue a pasta com os ficheiros do MIM@UF.",
    ),
    # V02 — report recognised
    "V02.unknown": (
        "Relatório não reconhecido: «{title}».",
        "Confirme que exportou um dos relatórios da lista e largue o ficheiro sem o alterar.",
    ),
    "V02.disabled": (
        "O relatório {report} ({title}) não é usado nesta versão do mimufs.",
        "Não precisa de o importar.",
    ),
    "V02.wrong_report": (
        "Este ficheiro é o {found} ({found_title}), não o {expected}.",
        "Largue-o no relatório {found}, ou use «Importar tudo» em «Rever e continuar».",
    ),
    # V03 — unit
    "V03.mismatch": (
        "A unidade «{found}» é diferente da do projeto («{expected}»).",
        "Volte a exportar com Unidade Funcional = {expected} e substitua o ficheiro.",
    ),
    "V03.missing": (
        "Não foi possível confirmar a unidade: não aparece no filtro, nas páginas nem nos dados.",
        "Confirme no MIM@UF que o filtro inclui Unidade Funcional = {expected}.",
    ),
    "V03.several": (
        "O ficheiro tem dados de mais do que uma unidade do projeto ({items}).",
        "Exporte uma extração por unidade (filtro «Unidade Funcional» com uma só unidade).",
    ),
    # V04 — period and slot
    "V04.no_period": (
        "Não foi possível ler o período ({what}) no filtro nem nas páginas.",
        "Exporte de novo, escolhendo {what} no MIM@UF.",
    ),
    "V04.outside_year": (
        "O período {period} está fora do período do projeto ({project}).",
        "Volte a exportar com {what} = {suggestion}.",
    ),
    "V04.outside_accepted": (
        "O mês {period} está fora do período do projeto ({project}) e dos meses aceites para "
        "este relatório.",
        "Volte a exportar com Mês = {suggestion}, ou aceite mais meses em «01 Projeto › "
        "Definições avançadas».",
    ),
    "V04.before_period_unused": (
        "O mês {period} fica antes do início do período do projeto ({project}) e não substitui "
        "nenhum mês do período.",
        "Pode continuar: esse mês não conta para a cobertura. Remova o ficheiro se não o quiser.",
    ),
    "V04.after_period": (
        "O mês {period} fica depois do fim do período do projeto ({project}); conta como "
        "{stands_for}.",
        "Este projeto aceita até {n} meses depois do fim («01 Projeto › Definições avançadas»): "
        "pode continuar. Se preferir, exporte {stands_for} e remova este mês.",
    ),
    "V04.after_period_unused": (
        "O mês {period} fica depois do fim do período do projeto ({project}) e não substitui "
        "nenhum mês do período.",
        "Este projeto aceita até {n} meses depois do fim («01 Projeto › Definições avançadas»): "
        "pode continuar. Esse mês não conta para a cobertura.",
    ),
    "V04.unexpected_month": (
        "O mês {period} não é um dos meses pedidos para este relatório ({expected}).",
        "Volte a exportar com Mês = {suggestion}.",
    ),
    "V04.gap_month": (
        "O mês {period} fica numa interrupção, fora dos períodos do projeto ({project}).",
        "Remova o ficheiro, ou corrija os períodos em «01 Projeto».",
    ),
    "V04.unknown_value": (
        "{key} «{value}» não corresponde a nenhuma das extrações pedidas ({expected}).",
        "Confirme o valor escolhido em {key} no MIM@UF e exporte de novo.",
    ),
    "V04.unknown_icpc_set": (
        "Os códigos ICPC do filtro não correspondem a nenhum dos lotes ({n} códigos).",
        "Use o botão «Copiar códigos» de cada lote e cole a lista no filtro ICPC do MIM@UF.",
    ),
    "V04.appointments_undated": (
        "{n} consulta{s} sem data válida.",
        "Confirme essas linhas no PDF; sem data não entram nos cálculos.",
    ),
    "V04.appointments_outside": (
        "{n} consulta{s} fora do período do projeto ({period}): de {first} a {last}.",
        "Não é grave: essas consultas não são usadas. Para as evitar, exporte só o período do "
        "projeto.",
    ),
    # V05 — filter vs pages
    "V05.conflict": (
        "O filtro indica {key} = {filter_value}, mas as páginas indicam {page_value}.",
        "Confirme o valor escolhido e volte a exportar com {key} = {filter_value}.",
    ),
    # V06 — required filter/page values
    "V06.value": (
        "{key} devia ser «{expected}», mas o ficheiro tem «{found}».",
        "Volte a exportar com {key} = {expected}.",
    ),
    "V06.value_tolerated": (
        "{key} devia ser «{expected}», mas o ficheiro tem «{found}». Os dados podem estar "
        "restringidos.",
        "Em geral, um só enfermeiro acompanha a lista do médico, por isso o ficheiro deve estar "
        "completo: «Continuar mesmo assim» aceita-o. Para toda a unidade, exporte de novo com "
        "{key} = {expected}.",
    ),
    "V06.missing": (
        "Não foi possível confirmar {key} = {expected}: não aparece no filtro nem nas páginas.",
        "Confirme no MIM@UF que escolheu {key} = {expected}.",
    ),
    "V06.slot_filter": (
        "Falta o filtro {key}, que identifica a extração.",
        "Escolha um só valor em {key} no MIM@UF e exporte de novo.",
    ),
    "V06.other_doctor": (
        "Exportou a página de outro médico em «{key}»: {found}.",
        "Escolha {key} = Total (ou o médico do projeto) e exporte de novo.",
    ),
    # V07 — columns
    "V07.missing": (
        "Falta a coluna «{expected}».",
        "Exporte o relatório sem esconder colunas (a ordem das colunas não importa).",
    ),
    "V07.untitled": (
        "Falta a coluna sem título com {name}, junto a «{beside}».",
        "Exporte o relatório sem esconder colunas (a ordem das colunas não importa).",
    ),
    "V07.extra": (
        "Coluna inesperada «{found}» (coluna {position}); será ignorada.",
        "Se acrescentou colunas no MIM@UF, exporte sem elas.",
    ),
    # V08 — rows
    "V08.empty": (
        "Relatório vazio: o ficheiro não tem linhas de dados.",
        "Confirme os filtros no MIM@UF; se o resultado é mesmo vazio, pode continuar.",
    ),
    # V09 — truncation
    "V09.truncated": (
        "O ficheiro tem {rows} linhas, o máximo deste formato: "
        "a exportação foi provavelmente cortada.",
        "Divida a extração (por exemplo, por período) e exporte cada parte em separado.",
    ),
    # V13 — the metadata block is complete (report name, filter, Páginas)
    "V13.title": (
        "O nome do relatório está incompleto ou alterado («{found}»); o mimufs reconheceu-o "
        "como {code} {how}.",
        "Exporte de novo sem editar o ficheiro: a primeira linha deve ser «{expected}».",
    ),
    "V13.title_text": (
        "O nome do relatório é «{found}», mas o esperado é «{expected}».",
        "Confirme que exportou o relatório {code} e não outro parecido.",
    ),
    "V13.filter_missing": (
        "Faltam campos no «Filtro do relatório»: {keys}.",
        "No MIM@UF, responda a todos os parâmetros pedidos ({keys}) antes de exportar.",
    ),
    "V13.filter_extra": (
        "O «Filtro do relatório» tem campos que não são pedidos: {keys}. Os dados podem estar "
        "restringidos.",
        "Exporte de novo só com os filtros indicados em «Como extrair».",
    ),
    "V13.pages_section": (
        "Falta a secção «Páginas» no cabeçalho do ficheiro.",
        "Exporte de novo sem editar o ficheiro, com as páginas indicadas em «Como extrair».",
    ),
    "V13.pages_missing": (
        "Faltam campos em «Páginas»: {keys}.",
        "Exporte de novo sem retirar páginas do relatório.",
    ),
    "V13.pages_extra": (
        "«Páginas» tem campos que não são pedidos, com um valor escolhido: {items}. Os dados podem "
        "estar restringidos.",
        "Escolha Total nesses campos (ou retire-os) e exporte de novo.",
    ),
    "V13.pages_tolerated": (
        "«Páginas» tem campos com um valor escolhido: {items}. Os dados podem estar restringidos.",
        "Em geral, um só enfermeiro acompanha a lista do médico, por isso o ficheiro deve estar "
        "completo: «Continuar mesmo assim» aceita-o. Para toda a unidade, escolha Total nesses "
        "campos e exporte de novo.",
    ),
    # V11 — duplicates
    "V11.same_file": (
        "Ficheiro idêntico a «{other}», que já foi importado.",
        "Remova um dos dois.",
    ),
    "V11.same_slot": (
        "A extração {slot} já tem outro ficheiro («{other}»).",
        "Remova o ficheiro que não quer usar.",
    ),
    # S01 — completeness
    "S01.missing_slots": (
        "Falta{plural_s} {n} extraç{plural_oes}: {items}.",
        "Exporte do MIM@UF as extrações em falta (ver «Como extrair»).",
    ),
    "S01.missing_months": (
        "Meses sem dados: {items}.",
        "Exporte os meses ou trimestres em falta.",
    ),
    "S01.missing_months_previous": (
        "Meses sem dados: {items}.",
        "Exporte os meses em falta ou, se ainda não estiverem disponíveis, os mesmos meses do "
        "ano anterior ({previous}).",
    ),
    "S01.overlap": (
        "Meses em mais de um ficheiro: {items}.",
        "Remova os ficheiros repetidos ou exporte períodos que não se sobreponham.",
    ),
    # S02 — ICPC coverage
    "S02.missing_set": (
        "Falta o lote {n} ({first} → {last}, {count} códigos).",
        "Copie os códigos do lote {n} («Copiar códigos») e exporte-o do MIM@UF.",
    ),
    "S02.missing": (
        "Faltam {n} códigos ICPC da lista de referência: {items}.",
        "Exporte o lote que os contém (botão «Copiar códigos»).",
    ),
    "S02.overlap": (
        "{n} códigos ICPC aparecem em mais de um ficheiro: {items}.",
        "Não é grave: as linhas repetidas são removidas na agregação. Confirme e continue.",
    ),
    # S05 — the project's doctor in the list of family doctors (PRD §6.2)
    "S05.doctor": (
        "O médico orientador («{doctor}») não aparece entre os médicos de família deste relatório.",
        "Escolha o nome exato (por exemplo: {closest}) ou corrija-o em «01 Projeto».",
    ),
    "S05.no_orientador": (
        "O projeto ainda não tem médico orientador.",
        "Escolha-o entre os médicos de família (por exemplo: {closest}) ou indique-o em "
        "«01 Projeto».",
    ),
    # S03 / S04 — consistency across the files of a report
    "S03.inconsistent": (
        "Os ficheiros deste relatório não têm {what} igual: {items}.",
        "Exporte todos os ficheiros com os mesmos filtros.",
    ),
    "S04.columns": (
        "Os ficheiros deste relatório não têm as mesmas colunas ({items}).",
        "Exporte todos os ficheiros com a mesma configuração de colunas.",
    ),
    # J01–J04 — join diagnostics of 03 Agregação (TECH_SPECS §8.5). Counts only, never IDs.
    "J01.nop_fallback": (
        "Utentes sem nº de utente SNS válido, identificados pelo NOP: {n} "
        "({resolved} associados ao nº SNS através de outro relatório).",
        "Reveja estes utentes em «04 Qualidade dos dados».",
    ),
    "J01.no_id": (
        "Linhas sem nº de utente nem NOP, deixadas fora do dataset: {n}.",
        "Confirme as exportações destes relatórios; as linhas continuam guardadas nos ficheiros "
        "importados.",
    ),
    "J02.not_in_list": (
        "Utentes presentes noutros relatórios mas ausentes da lista de inscritos "
        "(P01.01.L01): {n}.",
        "É normal para quem saiu da lista durante o período. Se forem muitos, confirme que o "
        "P01.01.L01 é do último mês do período e da unidade certa.",
    ),
    "J03.duplicates": (
        "Utentes repetidos na lista de inscritos (P01.01.L01): {n}.",
        "Confirme que não importou listas sobrepostas e exporte de novo o P01.01.L01. "
        "No dataset fica a primeira linha de cada utente.",
    ),
    "J04.unresolved_nop": (
        "Utentes só com NOP que nenhum relatório associa a um nº SNS: {n}.",
        "Ficam como linhas próprias no dataset (chave NOP:…); reveja-os em "
        "«04 Qualidade dos dados».",
    ),
}


def text(template: str, /, **values: object) -> tuple[str, str | None]:
    message, hint = TEMPLATES[template]
    return message.format(**values), (hint.format(**values) if hint else None)


def listing(items: Iterable[str], limit: int = 12) -> str:
    """``a, b, c`` or ``a, b, … (+9)`` for long lists."""
    items = list(items)
    if len(items) <= limit:
        return ", ".join(items)
    return ", ".join(items[:limit]) + f", … (+{len(items) - limit})"


def month_label(period: str) -> str:
    """``2024-07`` → ``Jul 2024``."""
    year, _, month = period.partition("-")
    try:
        return f"{MONTHS_PT[int(month) - 1]} {year}"
    except (ValueError, IndexError):
        return period


def plural(n: int, one: str, many: str) -> str:
    return one if n == 1 else many
