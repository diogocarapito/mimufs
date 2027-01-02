# Changelog

Todas as alterações relevantes do mimufs ficam registadas neste ficheiro.
O formato segue o [Keep a Changelog](https://keepachangelog.com/pt-PT/1.1.0/) e as versões seguem o
[Versionamento Semântico](https://semver.org/lang/pt-PT/).

Notas para quem mantém o projeto (em inglês, como o resto do código):

- Each release is a `## [X.Y.Z] - YYYY-MM-DD` section. The release workflow refuses a tag
  without a dated section for its version, and `scripts/build_site.py` turns the newest one into
  `site/version.json` (its first bullets become the update dialog's `notes_pt`).
- Entries are in PT-PT, written for clinicians, one line each.

## [Não publicado]

### Adicionado

- «Enfermeiro de Família» diferente de Total: o aviso passa a ter «Continuar mesmo assim», que aceita o ficheiro (em geral um só enfermeiro acompanha a lista do médico) e dá o relatório por concluído. Continua a não impedir de avançar.
- A Lista de consultas (SClínico) passa a ser opcional: sem ela, o dataset é construído com todos os utentes, mas sem a tabela «Consultas» nem o nº e a data da última consulta por utente; a página de Agregação e o dicionário de dados exportado explicam porquê.
- Episódios (P05.R01) e Risco de diabetes (P05.01.L02): bastam 6 meses do período; os meses sem dados são indicados, mas o relatório fica completo e não é preciso «Continuar mesmo assim». O número ajusta-se em «01 Projeto › Definições avançadas».
- Agregação: em «Opções de programador» o dataset pode ser exportado em .csv (um ficheiro por tabela, UTF-8) ou em .xlsx, para a pasta que escolher.
- Na barra de cima, o projeto aberto é identificado pelo médico e depois pela unidade e o período (em vez do nome do ficheiro).
- Em «Projetos», cada projeto tem como título o médico, com a unidade e o período por baixo, e a pasta sugerida para um projeto novo começa pelo nome do médico: vários médicos da mesma USF distinguem-se à primeira vista e não partilham a mesma pasta.
- Medicamentos (P06.01.01.L03): os ficheiros podem começar antes do período e os últimos 3 meses do período deixam de ser obrigatórios (em vez de «bastam 9 dos 12 meses»).
- «01 Projeto › Definições avançadas»: ajuste a cada projeto quantos meses antes do início são aceites, quantos dos últimos meses não são obrigatórios e quantos meses depois do fim são aceites com aviso.
- «Enfermeiro de Família» com um valor diferente de Total nas «Páginas» dá um aviso, mas já não impede de continuar.
- Ao guardar «01 Projeto» com outras unidades, orientadores ou datas, as verificações de «02 Extração e importação» são repetidas com uma barra de progresso, e o mimufs diz quantos relatórios foram verificados de novo.
- Ao ler uma pasta para um projeto novo e ao importar ficheiros, uma barra mostra o ficheiro em curso e a percentagem, com «Cancelar», como na construção do dataset.
- Passo 03 Agregação: «Construir dataset» junta todos os relatórios numa tabela de utentes (uma linha por utente, uma coluna 1/0 por ICPC, uma coluna por grupo farmacoterapêutico N3 com os nomes dos medicamentos, biometrias e análises com o valor e a data do registo), tabelas de eventos e tabelas de indicadores, top ICPC, famílias, novos diagnósticos por ICPC e episódios, e exporta tudo para um livro Excel.
- Biometria (P10.01.L01): Método, «Carga tabágica em UMA» e «Índice de Barthel» podem ser importados como extrações opcionais (não contam como em falta).
- Os relatórios do MIM@UF com os cabeçalhos de 2026 são aceites: «Flag Médico Família: Médico Família», campos que passaram de coluna para «Páginas» (médico de família, médico prescritor, motivo de isenção), novas colunas (grupos farmacoterapêuticos N2 a N5, método contracetivo), subcódigos ICPC (K86.001) e médicos escritos «NOME M:00000».
- Ao abrir uma pasta com extrações, o campo «Médico» também é preenchido a partir dos ficheiros (Médico de Registo / Médico Consulta); as Definições só servem quando os ficheiros não indicam nenhum médico.
- «Novo projeto» pergunta como quer começar: do zero (só a unidade e o período, e depois o tutorial de cada relatório) ou a partir de uma pasta com as extrações, de onde o mimufs descobre a unidade, o médico orientador, o médico e as datas e importa tudo.
- Ao importar, o mimufs confirma que o cabeçalho de cada ficheiro está completo: nome do relatório, campos do filtro (os parâmetros pedidos) e das páginas; o cartão «Metadados» diz se estão completos.
- Botão X nos projetos recentes para os remover da lista, com confirmação e a opção de mover os ficheiros para o Lixo.
- Importar arquivos .zip e .7z, também protegidos por palavra-passe: o mimufs pede a palavra-passe e não a guarda.
- Zona «Importar tudo» no topo da barra lateral da Extração & Importação, para largar de uma vez ficheiros, pastas e arquivos.
- A «Lista de consultas realizadas» do SClínico já se importa: o mimufs lê a tabela do PDF neste computador (ou um CSV) e verifica datas, números de utente e meses sem consultas.
- «Ver ficheiro» abre cada ficheiro importado ali mesmo, por baixo dele: o cabeçalho do relatório como no ficheiro exportado (nome, filtro, páginas) e a tabela de dados; podem estar vários abertos para comparar.
- Novos problemas › Utente: aceita também a coluna «Nº Novos Utentes».
- Médico orientador no projeto (até 3; o principal é verificado na lista de médicos de família) e até 3 unidades por projeto, cada uma com as suas extrações e a coluna «Unidade» nos dados.
- Quando há uma nova versão, aparece no topo da janela o botão «Descarregar atualização», com a ligação para as novidades no site; os projetos ficam como estão.

### Alterado

- A barra lateral de um projeto começa logo pelo conteúdo do passo (em 02, pela zona «Importar tudo»): saíram o bloco do projeto (unidade, médico, orientador, descrição) e o título do passo, que já estão na barra de título e na barra de passos.
- O passo 05 passa a ser «Cálculos» (LDL por Friedewald, SCORE2, doença renal crónica, IMC); o mapeamento dos tipos de consulta passa para 03 Agregação.
- Os relatórios de um só mês (Inscritos, Problemas, Top problemas, Análises…) aceitam qualquer mês do período, não só o último: já não aparece «não é um dos meses pedidos».
- «Flag Médico Família: Médico Família» é aceite em todos os relatórios (por exemplo, Medicação por utente), além de «Total».
- Medicação por utente (P06.01.01.L03) organiza-se por mês (já não por trimestre): bastam 9 dos 12 meses, e um mês ainda indisponível pode ser substituído pelo mesmo mês do ano anterior.
- Biometria (P10.01.L01) aceita qualquer mês do período quando o último ainda não está disponível.
- Colesterol total aceita os dois códigos de análise em uso (650410 e 651029), sem aviso de ficheiro repetido.
- Top problemas (P04.R06) aceita dois ficheiros: o da unidade (Médico Familia = Total) e o da lista do médico orientador.
- Episódios (P05.R01) aceita um ficheiro com o Ano ou ficheiros por Mês que juntos cubram o ano; os meses em falta são indicados.
- Linhas sem número de utente SNS válido já não são assinaladas ao importar: passam a ser verificadas em «04 Qualidade dos dados» (o cartão de informação continua a mostrar quantas são).
- Nova secção «Doenças» com os relatórios P05 (Episódios por ICPC e Risco de diabetes).
- Inscritos › Utente (P01.01.L01) passa a precisar só do último mês do período (já não se pede janeiro).
- «+ Novo projeto» abre logo o ecrã do projeto, no passo 01 Projeto, em vez de uma janela à parte; o projeto só é criado em «Criar projeto».
- Extração e importação no mesmo passo (02), um sub-passo por relatório: enquanto não há ficheiros, mostra como extrair e o que o ficheiro deve ter; depois, os ficheiros com os erros e avisos de cada um logo abaixo, e «Como extrair» fica recolhido.
- Os ficheiros recusados na última importação aparecem só no relatório que estava aberto e em «Rever e continuar»; ao mudar de relatório deixam de aparecer.
- Extrações em falta (um mês, uma extração, um lote ICPC) continuam a aparecer como aviso, mas já não impedem de avançar nem pedem «Continuar mesmo assim»; o relatório explica porque é melhor tê-lo completo.
- As colunas são procuradas pelo título, por qualquer ordem: um ficheiro com as colunas noutra ordem já não dá erro.
- O campo «Médico» passa a ser quem faz o projeto; o nome verificado na lista de médicos de família é o do médico orientador.
- O painel da direita mostra só os metadados; os erros, avisos e a tabela de cada ficheiro aparecem ao centro, junto do ficheiro.
- Os ficheiros importam-se num só sítio, «Importar tudo», à esquerda; o registo de validação começa fechado.
- Os passos do projeto (01 a 06) passam para uma barra horizontal no topo, com o estado de cada um (concluído, incompleto, com erros, bloqueado); a barra lateral mostra só os sub-passos do passo aberto.
- Novo logótipo, com barras horizontais.

### Removido

- Medicamentos por DCI e médico (P06.01.R02) e MCDT prescritos › Utente (P07.01.01.L01) ficam escondidos por agora.
- Os relatórios «Contactos atuais» (P01.01.L04) e «Cumpridores por médico» (P02.01.R04) saem da lista, por agora.
- A zona para largar ficheiros em cada relatório e o estado («Válido», «Incompleto», «Erro») no canto superior direito: a mesma informação está na barra lateral.
- A nota de privacidade da página inicial e o indicador «offline · 0 ligações de rede» na barra do topo (a política não muda: a única ligação continua a ser a verificação de novas versões).

### Corrigido

- Problemas › Utente (P04.01.L01) exportado como texto (os ficheiros grandes, de ~10 MB) era recusado como «não é um Excel verdadeiro», por causa do filtro longo com os códigos ICPC.
- «Flag Médico Família = Total» é aceite onde se pedia «C/ Med Fam» (Inscritos › Utente, Resultados de análises, Biometrias), e a unidade pode estar só nas «Páginas» em vez do «Filtro do relatório»: já não dão aviso.
- Indicadores da unidade e Indicadores por médico (P02.01.R01, P02.01.R03) aceitam qualquer mês do período, para quando o último ainda não está disponível no MIM@UF.
- Dados dos utentes (P01.01.L03) aceita «Médico Familia» nas «Páginas» (Total ou o médico do projeto) sem aviso.
- Ao abrir um projeto depois de uma atualização, os relatórios são verificados de novo: os avisos que a nova versão já não dá desaparecem sem reimportar.
- Os ficheiros que o MIM@UF exporta como texto com o nome .xls (texto Unicode separado por tabulações, que o Excel abre sem aviso) já se importam; antes eram recusados como «não é um Excel verdadeiro».
- No macOS, o ícone na Dock passa a ter o mesmo tamanho que o das outras aplicações.
- Um clique em qualquer ponto do cartão de um projeto recente (incluindo o nome) abre o projeto.

## [0.0.3] - 2026-12-02

Segunda versão de teste (M1 — Extração e importação). Já cria projetos, importa e verifica os relatórios do MIM@UF; ainda não junta nem exporta os dados.

### Adicionado

- Página inicial com projetos recentes, «Novo projeto» e «Abrir projeto…».
- O período do projeto define-se por datas (início e fim, ao dia), com períodos extra para interrupções como uma licença; as extrações pedidas seguem o período.
- Cada projeto é uma pasta no seu computador, com cópia exata de cada ficheiro importado.
- Passo «Extração & Importação»: um sub-passo por relatório, com as extrações necessárias, as instruções e uma zona para largar ficheiros ou pastas.
- O mimufs reconhece o relatório e a extração (mês, trimestre, lote ICPC, análise, tipo de dado) pelo cabeçalho de cada ficheiro, sem depender do nome.
- Verificações de cada ficheiro e de cada relatório (V01–V12, S01–S05), cada uma a dizer o que está mal, onde e como corrigir.
- Botão «Copiar códigos» para colar os 3 lotes de códigos ICPC no MIM@UF.
- «Continuar mesmo assim» para avisos aceites, e relatórios opcionais que podem ser dispensados.
- «Rever e continuar»: o estado de todos os relatórios e a importação de todos os ficheiros de uma vez.
- Ficha de metadados por relatório, com «copiar resumo».
- Definições (médico, tema, verificação de novas versões) e gestão dos dicionários (medicamentos editável).

### Alterado

- Novo logótipo e ícone da aplicação, também no site.

## [0.0.2] - 2026-11-24

Primeira versão de teste publicada (M0 — Fundações). Ainda não processa projetos.

### Adicionado

- Primeira versão instalável para Windows e macOS 14 ou mais recente (Apple Silicon e Intel). Linux numa versão futura.
- Leitura dos ficheiros exportados do MIM@UF (incluindo os `.xls` que na verdade são `.xlsx`).
- Reconhecimento automático dos 17 relatórios do MIM@UF a partir do cabeçalho de cada ficheiro.
- Java incluído na aplicação para ler o PDF de consultas do SClínico (não é preciso instalar nada).
- Proteção de rede: a aplicação não consegue enviar dados para a internet.
- Aviso de novas versões, que pode ser ignorado.
- Temas claro e escuro.

### Corrigido

- No Windows, o PDF de consultas com acentos (por exemplo, «Médico») passa a ser lido corretamente.

## [0.0.1] - 2026-11-24 [NÃO PUBLICADA]

A compilação para Linux falhou e nenhum ficheiro foi publicado. Substituída pela 0.0.2.
