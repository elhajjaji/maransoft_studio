# Guia do utilizador do MaranSoft Studio

O MaranSoft Studio cria aplicações web a partir de uma descrição escrita. Descreve a necessidade; agentes escrevem, constroem e testam a aplicação; depois o Studio implementa-a. Em seguida, faz a aplicação evoluir através de pedidos sucessivos, e pode exportá-la para a implementar noutro lado. A descrição pode ser escrita em qualquer língua: a aplicação gerada usa a língua da descrição.

Este guia segue a ordem de utilização: abrir o Studio, criar uma aplicação, acompanhar a sua construção, utilizá-la, fazê-la evoluir, exportá-la e eliminá-la. A última parte destina-se aos administradores.

## Arquitetura

O esquema de arquitetura no topo deste guia mostra os componentes do produto:

- **Interface web**: o que vê no navegador (início, nova aplicação, ficha da aplicação, espaço e utilização, definições, ajuda).
- **Servidor do Studio**: regista as aplicações, lança as construções (várias ao mesmo tempo), interrompe-as, mede o espaço em disco e prepara as exportações.
- **Agentes** (Claude): o Redator estrutura a descrição; o Programador escreve o código e os testes, e depois corrige o que os controlos assinalam.
- **Harness**: o modelo de aplicação (Python, FastAPI), os controlos de qualidade (testes, estilo, tipagem) e a implementação com Docker.
- **Forgejo integrado** (modo servidor): o Git integrado guarda um repositório por aplicação; o seu registo de imagens Docker guarda a imagem de cada versão; as suas contas servem para iniciar sessão no Studio.
- **Serviços externos opcionais**: Azure DevOps (repositório e pipeline), JFrog (imagens), Kubernetes (implementação).
- **Aplicação gerada**: uma pasta por aplicação, com o seu código, os testes, a descrição e a imagem Docker.
- **Exportação**: a imagem e scripts para Windows e Linux que a enviam para um registo e a implementam com Docker Compose ou Kubernetes.

## Abrir o Studio

- **No seu posto de trabalho**: faça duplo clique em `Studio.cmd` (na pasta `studio`), ou escreva `/app-harness:studio` no Claude Code. O Studio abre no navegador num endereço `127.0.0.1` e só funciona neste posto.
- **No servidor da equipa**: abra o endereço do Studio (por exemplo `http://studio.<domínio>/`) e inicie sessão com a sua conta Forgejo. Gere as suas próprias aplicações; os administradores gerem todas as aplicações.

A língua da interface escolhe-se no menu de línguas (English, Français, العربية, Español, Italiano, Português, Русский, हिन्दी, 中文); a escolha fica memorizada no navegador.

A página inicial mostra o número de aplicações, as que estão online, o estado das ferramentas do posto e as tarefas em curso.

## Criar uma aplicação

Clique em **«Nova aplicação»**. O assistente tem quatro passos; a pré-visualização à direita atualiza-se enquanto escreve.

### 1. A ideia

- **Nome da aplicação**: o nome legível, por exemplo «Aplicação de gestão de despesas».
- **Descrição**: o que a aplicação deve fazer, para quem, com que dados e que regras. Escreva em Markdown (títulos `#`, listas `-`, `**negrito**`). Se necessário, parta de um **modelo** (inventário, reservas, pedidos com aprovação, plano em branco).
- **«Melhorar com o agente Redator»**: o agente estrutura as suas notas e documentos, e enumera os pontos a decidir.
- **Documentos** (opcional): cadernos de encargos, atas de reuniões, anexos, maquetas. Todos os formatos: Word, Excel, PowerPoint, PDF, e-mails, imagens, texto.
- **Slogan** (opcional): mostrado sob o título; se estiver vazio, usa-se a primeira linha da descrição.
- **Pasta da aplicação**: calculada a partir do nome. A última pasta é o **nome técnico**: minúsculas sem acentos, palavras de ligação removidas (application, app, of, the…), palavras unidas por `_`, com o seu trigrama como prefixo. Exemplo: «Expense management application» dá `ael_expense_management`. O caminho é recalculado sempre que o nome muda. Pode alterá-lo; uma pasta-mãe em falta será criada.

A mensagem verde sob o nome confirma o nome técnico e a pasta. Uma mensagem vermelha explica o que está a bloquear (pasta já em uso, caminho incompleto…).

### 2. O modelo

Escolha o tipo de aplicação. O modelo «Aplicação web Python» fornece uma API, uma interface web, testes e um Dockerfile.

### 3. Aspeto e opções

- **Cor da faixa**: cada utilizador pode alterá-la depois.
- **Prefixo Docker**: acrescentado aos nomes dos contentores e da imagem (por exemplo `app-expense-management`).
- **Opções**: repositório Git, instalação, controlos de qualidade, construção pelo agente Programador, implementação Docker, publicação da imagem e **«Diagnóstico do Claude»**: um relatório dos erros relacionados com o Claude, útil para detetar um bloqueio ao nível da sua organização.

### 4. Rever e criar

Leia o resumo e clique em **«Criar a aplicação»**.

## Acompanhar uma construção

- O **registo do agente** mostra cada passo em direto: modelo, Git, instalação, construção, controlos, implementação.
- A mensagem «o agente continua a trabalhar» aparece durante raciocínios longos: a construção não está bloqueada.
- **Várias construções ao mesmo tempo**: durante uma construção, «Iniciar outra aplicação em paralelo» volta a abrir o assistente. A ampulheta da barra lateral enumera as tarefas em curso.
- **«Interromper e eliminar tudo»** para a construção a qualquer momento e apaga o que foi construído: código, pasta, contentores, imagem e repositório.
- **Diagnóstico do Claude** (se a opção estiver assinalada): o resultado indica se os erros vêm da política da sua organização, da autenticação, de uma quota ou da rede. «Transferir o relatório» dá os detalhes, sem qualquer segredo.

## Utilizar a aplicação gerada

- A partir da sua ficha: **«Iniciar»** arranca a aplicação, **«Abrir»** mostra-a no navegador.
- **O início de sessão é obrigatório.** A conta de administrador chama-se `admin`; a sua palavra-passe de desenvolvimento é definida por `APP_ADMIN_PASSWORD`. Altere-a antes de qualquer utilização real (ficheiro `.env` da aplicação ou da exportação).
- O administrador da aplicação cria as contas das outras pessoas.

## Fazer evoluir uma aplicação

1. Abra a ficha da aplicação, separador **«Descrição»**.
2. Escreva um pedido (adição, remoção, correção, melhoria) e clique em **«Adicionar o pedido»**. A versão original mantém-se intacta; cada pedido guarda o seu autor e a sua data.
3. O Studio escreve a descrição atualizada na pasta da aplicação para os agentes. O histórico mostra os pedidos **integrados** e os **por integrar**: o agente Programador pega nestes últimos na construção seguinte.

Uma **revisão completa** substitui o texto de base quando quer recomeçar a partir de um texto limpo.

## Espaço e utilização

O menu **«Espaço e utilização»** mostra, para cada aplicação:

- o espaço ocupado por cada parte: código, histórico Git, ambiente Python, dependências, imagens e volumes Docker;
- a parte da imagem que pertence apenas à aplicação (o resto é partilhado com as outras);
- o número de arranques e de aberturas do código, e a data da última utilização;
- acesso rápido à pasta, ao código (VS Code) e ao caminho;
- **«Eliminar e libertar»**, que mostra o espaço libertado antes de eliminar.

Ordene por tamanho, por utilização ou por antiguidade para identificar as aplicações que já não são usadas.

## Exportar e implementar noutro lado

Na ficha da aplicação, cartão **«Exportar para implementar noutro lado»**:

1. Assinale ou não **«Incluir a imagem»**: um ficheiro de várias centenas de MB, útil quando o servidor de destino não consegue aceder ao registo.
2. Clique em **«Exportar a imagem e os scripts»** e depois em **«Transferir o .zip»** ou **«Abrir a pasta»**.
3. Na exportação, abra `docker/.env` e **substitua `CHANGE_ME`** pela palavra-passe de administrador escolhida. Os scripts de implementação recusam arrancar enquanto isto não for feito.

A exportação contém:

- `push.ps1` (Windows) e `push.sh` (Linux): enviam a imagem para um registo, depois de `docker login`, e atualizam `APP_IMAGE` em `docker/.env`.
- `deploy-docker.ps1` e `deploy-docker.sh`: arrancam a aplicação com `docker/docker-compose.yml` e `docker/.env`.
- `deploy-kube.ps1` e `deploy-kube.sh`: aplicam `kube/app.yaml` (Deployment, Service, Ingress) com `kubectl` e criam o segredo da aplicação a partir de `docker/.env`.
- `README.md`: os comandos exatos para esta aplicação.

Exemplos em Windows:

```
.\push.ps1 -Registry registry.example.com/team -Version 1.0.0
.\deploy-docker.ps1
.\deploy-kube.ps1 -Namespace team-di -Domain apps.example.com
```

Em Linux: `./push.sh registry.example.com/team 1.0.0`, `./deploy-docker.sh`, `./deploy-kube.sh team-di apps.example.com`.

Quando o registo, o namespace e o domínio estão definidos no Studio (ver Administração), os scripts funcionam sem argumentos.

## Eliminar uma aplicação

- **«Retirar da lista»** mantém a pasta e o repositório.
- **«Eliminar a aplicação…»** apaga o código, o histórico Git, os contentores, a imagem, os volumes e o repositório. Uma pré-visualização enumera o que será eliminado; volte a escrever o nome da aplicação para confirmar. Os elementos alojados noutro lado (Azure DevOps, JFrog, Kubernetes) são enumerados com a respetiva ligação, para eliminar na ferramenta em causa.
- Eliminar uma aplicação em construção para a construção e apaga tudo.

## Administração

As páginas **Definições**, **Ligações** e **Contas** estão protegidas: palavra-passe de administrador num posto, função de administrador no servidor.

### Definições

- **Geral**: prefixo Docker predefinido, pasta-mãe predefinida, **o seu trigrama** (por exemplo `AEL`). Sem trigrama, o Studio deduz-o do seu nome no Git (Nome Apelido → NAP). **Organização** e **Equipa**: mostradas na assinatura do Studio e das aplicações geradas (por predefinição «A minha organização» e «A minha equipa»).
- **Exportação e implementação**: valores usados nos scripts de exportação.
  - incluir a imagem por predefinição;
  - registo de imagens (vazio: o do JFrog);
  - porta no servidor Docker, ambiente, login de administrador da aplicação;
  - para Kubernetes: namespace, domínio, classe de ingress, segredo TLS (endereço https), segredo de obtenção de imagens, número de réplicas, memória máxima. Vazio: valores da ligação Kubernetes.
- **Git**: autor dos commits, padrão de endereço do repositório remoto, ramo, push automático.

O Studio não guarda nenhuma palavra-passe das aplicações. Os tokens (Git, JFrog, Azure DevOps, Kubernetes) são entregues às ferramentas do posto, nunca escritos em texto simples.

### Ligações

Todas opcionais e desativadas por predefinição:

- **JFrog**: publica a imagem de cada aplicação.
- **Azure DevOps**: repositório e pipeline (controlos de qualidade e depois imagem Docker).
- **Kubernetes**: implementa a imagem num namespace, no endereço `<nome>.<domínio>`.

### Contas (modo servidor)

Criação de contas, função (utilizador ou administrador), palavra-passe e ativação. São as contas do Forgejo integrado.

## Perguntas frequentes

- **«A pasta já existe e não está vazia»**: mude o nome da aplicação ou altere a última pasta do caminho.
- **O nome técnico não tem o meu trigrama**: preencha «O seu trigrama» em Definições > Geral.
- **«recusado: comando bloqueado pela política do Claude Code»** no registo: a política da sua organização proíbe alguns comandos ao agente. O próprio Studio executa os controlos de qualidade depois do agente, e a construção continua. Para obter um relatório, assinale a opção «Diagnóstico do Claude».
- **«O Docker não responde»**: inicie o Docker Desktop e depois repita a ação ou «Medir novamente».
- **A exportação demora muito**: a imagem é construída se ainda não existir e depois guardada no ficheiro `.tar`. Desassinale «Incluir a imagem» se o servidor de destino conseguir aceder ao registo.
