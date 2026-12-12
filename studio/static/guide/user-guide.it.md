# Guida utente di MaranSoft Studio

MaranSoft Studio crea applicazioni web a partire da una descrizione scritta. Lei descrive l'esigenza; degli agenti scrivono, costruiscono e testano l'applicazione; poi lo Studio la distribuisce. In seguito la fa evolvere con richieste successive, e può esportarla per distribuirla altrove. La descrizione può essere scritta in qualsiasi lingua: l'applicazione generata usa la lingua della descrizione.

Questa guida segue l'ordine d'uso: aprire lo Studio, creare un'applicazione, seguirne la costruzione, usarla, farla evolvere, esportarla, eliminarla. L'ultima parte è per gli amministratori.

## Architettura

Lo schema di architettura in cima a questa guida mostra i componenti del prodotto:

- **Interfaccia web**: ciò che vede nel browser (home, nuova applicazione, scheda dell'applicazione, spazio e utilizzo, impostazioni, aiuto).
- **Server dello Studio**: registra le applicazioni, avvia le costruzioni (più di una alla volta), le interrompe, misura lo spazio su disco e prepara le esportazioni.
- **Agenti** (Claude): il Redattore struttura la descrizione; lo Sviluppatore scrive il codice e i test, poi corregge ciò che segnalano i controlli.
- **Harness**: il modello di applicazione (Python, FastAPI), i controlli di qualità (test, stile, tipizzazione) e la distribuzione Docker.
- **Forgejo integrato** (modalità server): il Git integrato conserva un repository per applicazione; il suo registro di immagini Docker conserva l'immagine di ogni versione; i suoi account servono per accedere allo Studio.
- **Servizi esterni facoltativi**: Azure DevOps (repository e pipeline), JFrog (immagini), Kubernetes (distribuzione).
- **Applicazione generata**: una cartella per applicazione, con il suo codice, i test, la descrizione e l'immagine Docker.
- **Esportazione**: l'immagine più script Windows e Linux per inviarla a un registro e distribuirla con Docker Compose o Kubernetes.

## Aprire lo Studio

- **Sulla sua postazione**: faccia doppio clic su `Studio.cmd` (nella cartella `studio`), oppure digiti `/app-harness:studio` in Claude Code. Lo Studio si apre nel browser a un indirizzo `127.0.0.1` e funziona solo su questa postazione.
- **Sul server del team**: apra l'indirizzo dello Studio (per esempio `http://studio.<dominio>/`) e acceda con il suo account Forgejo. Lei gestisce le sue applicazioni; gli amministratori gestiscono tutte le applicazioni.

La lingua dell'interfaccia si sceglie dal menu delle lingue (English, Français, العربية, Español, Italiano, Português, Русский, हिन्दी, 中文); la scelta viene ricordata nel browser.

La home mostra il numero di applicazioni, quelle online, lo stato degli strumenti della postazione e le attività in corso.

## Creare un'applicazione

Faccia clic su **«Nuova applicazione»**. La procedura guidata ha quattro passaggi; l'anteprima a destra si aggiorna mentre scrive.

### 1. L'idea

- **Nome dell'applicazione**: il nome leggibile, per esempio «Applicazione di gestione delle spese».
- **Descrizione**: che cosa deve fare l'applicazione, per chi, con quali dati e quali regole. Scriva in Markdown (titoli `#`, elenchi `-`, `**grassetto**`). Se serve, parta da un **modello** (inventario, prenotazioni, richieste con approvazione, piano vuoto).
- **«Migliora con l'agente Redattore»**: l'agente struttura le sue note e i documenti, ed elenca i punti da decidere.
- **Documenti** (facoltativo): capitolati, verbali di riunione, allegati, mock-up. Tutti i formati: Word, Excel, PowerPoint, PDF, e-mail, immagini, testo.
- **Slogan** (facoltativo): mostrato sotto il titolo; se vuoto, si usa la prima riga della descrizione.
- **Cartella dell'applicazione**: calcolata dal nome. L'ultima cartella è il **nome tecnico**: minuscole senza accenti, parole di riempimento rimosse (application, app, of, the…), parole unite da `_`, con il suo trigramma come prefisso. Esempio: «Expense management application» dà `ael_expense_management`. Il percorso viene ricalcolato a ogni modifica del nome. Può modificarlo; una cartella padre mancante verrà creata.

Il messaggio verde sotto il nome conferma il nome tecnico e la cartella. Un messaggio rosso spiega che cosa blocca (cartella già in uso, percorso incompleto…).

### 2. Il modello

Scelga il tipo di applicazione. Il modello «Applicazione web Python» fornisce un'API, un'interfaccia web, dei test e un Dockerfile.

### 3. Aspetto e opzioni

- **Colore della barra**: ogni utente può cambiarlo in seguito.
- **Prefisso Docker**: aggiunto ai nomi dei container e dell'immagine (per esempio `app-expense-management`).
- **Opzioni**: repository Git, installazione, controlli di qualità, costruzione da parte dell'agente Sviluppatore, distribuzione Docker, pubblicazione dell'immagine e **«Diagnostica Claude»**: un rapporto degli errori legati a Claude, utile per individuare un blocco a livello della sua organizzazione.

### 4. Verificare e creare

Rilegga il riepilogo, poi faccia clic su **«Crea l'applicazione»**.

## Seguire una costruzione

- Il **registro dell'agente** mostra ogni passaggio in diretta: modello, Git, installazione, costruzione, controlli, distribuzione.
- Il messaggio «l'agente sta ancora lavorando» compare durante i ragionamenti lunghi: la costruzione non è bloccata.
- **Più costruzioni alla volta**: durante una costruzione, «Avvia un'altra applicazione in parallelo» riapre la procedura guidata. La clessidra nella barra laterale elenca le attività in corso.
- **«Interrompi ed elimina tutto»** ferma la costruzione in qualsiasi momento e cancella ciò che è stato costruito: codice, cartella, container, immagine e repository.
- **Diagnostica Claude** (se l'opzione è selezionata): il risultato indica se gli errori dipendono dalla policy della sua organizzazione, dall'autenticazione, da una quota o dalla rete. «Scarica il rapporto» fornisce i dettagli, senza alcun segreto.

## Usare l'applicazione generata

- Dalla sua scheda: **«Avvia»** avvia l'applicazione, **«Apri»** la mostra nel browser.
- **L'accesso è obbligatorio.** L'account amministratore si chiama `admin`; la sua password di sviluppo è definita da `APP_ADMIN_PASSWORD`. La cambi prima di qualsiasi uso reale (file `.env` dell'applicazione o dell'esportazione).
- L'amministratore dell'applicazione crea gli account delle altre persone.

## Far evolvere un'applicazione

1. Apra la scheda dell'applicazione, scheda **«Descrizione»**.
2. Scriva una richiesta (aggiunta, rimozione, correzione, miglioramento), poi faccia clic su **«Aggiungi la richiesta»**. La versione originale resta intatta; ogni richiesta conserva il suo autore e la sua data.
3. Lo Studio scrive la descrizione aggiornata nella cartella dell'applicazione per gli agenti. La cronologia mostra le richieste **integrate** e quelle **da integrare**: l'agente Sviluppatore prende in carico queste ultime alla costruzione successiva.

Una **revisione completa** sostituisce il testo di base quando vuole ripartire da un testo pulito.

## Spazio e utilizzo

Il menu **«Spazio e utilizzo»** mostra, per ogni applicazione:

- lo spazio occupato da ogni parte: codice, cronologia Git, ambiente Python, dipendenze, immagini e volumi Docker;
- la quota dell'immagine che appartiene solo all'applicazione (il resto è condiviso con le altre);
- il numero di avvii e di aperture del codice, e la data dell'ultimo utilizzo;
- l'accesso rapido alla cartella, al codice (VS Code) e al percorso;
- **«Elimina e libera»**, che mostra lo spazio liberato prima di eliminare.

Ordini per dimensione, per utilizzo o per anzianità per individuare le applicazioni che non si usano più.

## Esportare e distribuire altrove

Nella scheda dell'applicazione, riquadro **«Esporta per distribuire altrove»**:

1. Selezioni o meno **«Includi l'immagine»**: un file di diverse centinaia di MB, utile quando il server di destinazione non può raggiungere il registro.
2. Faccia clic su **«Esporta l'immagine e gli script»**, poi su **«Scarica lo .zip»** o **«Apri la cartella»**.
3. Nell'esportazione, apra `docker/.env` e **sostituisca `CHANGE_ME`** con la password di amministratore scelta. Gli script di distribuzione si rifiutano di partire finché non lo ha fatto.

L'esportazione contiene:

- `push.ps1` (Windows) e `push.sh` (Linux): inviano l'immagine a un registro, dopo `docker login`, e aggiornano `APP_IMAGE` in `docker/.env`.
- `deploy-docker.ps1` e `deploy-docker.sh`: avviano l'applicazione con `docker/docker-compose.yml` e `docker/.env`.
- `deploy-kube.ps1` e `deploy-kube.sh`: applicano `kube/app.yaml` (Deployment, Service, Ingress) con `kubectl` e creano il secret dell'applicazione da `docker/.env`.
- `README.md`: i comandi esatti per questa applicazione.

Esempi su Windows:

```
.\push.ps1 -Registry registry.example.com/team -Version 1.0.0
.\deploy-docker.ps1
.\deploy-kube.ps1 -Namespace team-di -Domain apps.example.com
```

Su Linux: `./push.sh registry.example.com/team 1.0.0`, `./deploy-docker.sh`, `./deploy-kube.sh team-di apps.example.com`.

Quando il registro, il namespace e il dominio sono impostati nello Studio (vedere Amministrazione), gli script funzionano senza argomenti.

## Eliminare un'applicazione

- **«Rimuovi dall'elenco»** conserva la cartella e il repository.
- **«Elimina l'applicazione…»** cancella il codice, la cronologia Git, i container, l'immagine, i volumi e il repository. Un'anteprima elenca ciò che verrà eliminato; digiti di nuovo il nome dell'applicazione per confermare. Gli elementi ospitati altrove (Azure DevOps, JFrog, Kubernetes) sono elencati con il loro link, da eliminare nello strumento interessato.
- Eliminare un'applicazione in costruzione ferma la costruzione e cancella tutto.

## Amministrazione

Le pagine **Impostazioni**, **Connessioni** e **Account** sono protette: password di amministratore su una postazione, ruolo di amministratore sul server.

### Impostazioni

- **Generale**: prefisso Docker predefinito, cartella padre predefinita, **il suo trigramma** (per esempio `AEL`). Senza trigramma, lo Studio lo ricava dal suo nome Git (Nome Cognome → NCO). **Organizzazione** e **Team**: mostrati nella firma dello Studio e delle applicazioni generate (per impostazione predefinita «La mia organizzazione» e «Il mio team»).
- **Esportazione e distribuzione**: valori usati negli script di esportazione.
  - includere l'immagine per impostazione predefinita;
  - registro di immagini (vuoto: quello di JFrog);
  - porta sul server Docker, ambiente, login amministratore dell'applicazione;
  - per Kubernetes: namespace, dominio, classe di ingress, secret TLS (indirizzo https), secret di pull delle immagini, numero di repliche, memoria massima. Vuoto: valori della connessione Kubernetes.
- **Git**: autore dei commit, modello di indirizzo del repository remoto, branch, push automatico.

Lo Studio non memorizza alcuna password delle applicazioni. I token (Git, JFrog, Azure DevOps, Kubernetes) sono affidati agli strumenti della postazione, mai scritti in chiaro.

### Connessioni

Tutte facoltative, disattivate per impostazione predefinita:

- **JFrog**: pubblica l'immagine di ogni applicazione.
- **Azure DevOps**: repository e pipeline (controlli di qualità, poi immagine Docker).
- **Kubernetes**: distribuisce l'immagine in un namespace, all'indirizzo `<nome>.<dominio>`.

### Account (modalità server)

Creazione di account, ruolo (utente o amministratore), password e attivazione. Sono gli account del Forgejo integrato.

## Domande frequenti

- **«La cartella esiste già e non è vuota»**: cambi il nome dell'applicazione o modifichi l'ultima cartella del percorso.
- **Il nome tecnico non ha il mio trigramma**: imposti «Il tuo trigramma» in Impostazioni > Generale.
- **«rifiutato: comando bloccato dalla policy di Claude Code»** nel registro: la policy della sua organizzazione vieta alcuni comandi all'agente. Lo Studio esegue da sé i controlli di qualità dopo l'agente, e la costruzione prosegue. Per un rapporto, selezioni l'opzione «Diagnostica Claude».
- **«Docker non risponde»**: avvii Docker Desktop, poi riprovi l'azione o «Misura di nuovo».
- **L'esportazione è lunga**: l'immagine viene costruita se non esiste ancora, poi salvata nel file `.tar`. Deselezioni «Includi l'immagine» se il server di destinazione può raggiungere il registro.
