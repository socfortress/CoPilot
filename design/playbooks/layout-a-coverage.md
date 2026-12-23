# Playbooks — copertura delle funzioni attuali nel layout A

Controllo fatto il 2026-12-21 sul commit `8e47392bb` (branch `1316-correlation-engine-for-copilot-searches-detections`).

Serve a non perdere funzioni quando il layout A (due modalità, Build e Run, sullo stesso canvas) verrà implementato.
Le schermate citate (A1…A8, A4b, A5b, A5c) sono quelle dell'artifact "Playbooks — proposte di layout", versione 25:
https://claude.ai/artifact/JHd7Rh84mCjNeKEKiNwaHY

## Stati

| Stato | Significato |
|---|---|
| **Sì** | Disegnata in A. |
| **Parziale** | Disegnata in A, ma solo una parte dei suoi comandi. |
| **Prevista** | Ha il suo contenitore in A (stesso pannello, stessa card), ma non è disegnata: va riportata com'è. |
| **Manca** | Nessun posto in A: va deciso dove metterla. |
| **Da correggere** | A la disegna in modo diverso da come funziona. |

## Riepilogo

| Stato | Voci |
|---|---|
| Sì | 66 |
| Parziale | 11 |
| Prevista | 51 |
| Manca | 18 |
| Da correggere | 2 |
| **Totale** | **148** |

Le 18 voci **Manca**: 1.9, 2.9, 4.11, 4.13, 4.14, 4.19, 7.2, 7.3, 8.7, 8.11, 8.12, 8.17, 9.6, 9.7, 9.8, 9.9, 10.8, 10.9.
Le 2 voci **Da correggere**: 4.6, 10.1.

## Decisioni prese in implementazione

Le 18 voci **Manca** e le 2 **Da correggere** hanno ora un posto. Regola seguita: una funzione, un solo posto; i
componenti esistenti sono stati spostati nei nuovi contenitori senza riscriverli, così nessun comando si perde.

| # | Funzione | Posto scelto | Fatto |
|---|---|---|---|
| 1.9 | Avvisi di sistema (simulazione, catalogo non disponibile) | Restano la fascia degli avvisi sotto la barra | Sì |
| 2.9 | Eliminare un playbook salvato | Cestino sulla riga, Library › Saved | Sì |
| 4.6 | Percorso "on failure" | Resta una connessione dal nodo: il menu "If it fails" del wireframe non si fa | Sì |
| 4.11 | Direzione del layout | Toolbar del canvas (solo in Build) | Sì |
| 4.13 | Data link | Toolbar del canvas | Sì |
| 4.14 | Go to block | Toolbar del canvas | Sì |
| 4.19 | Run non disegnabile | Messaggio sul canvas: "Open the run log", "Edit as new playbook" | Sì |
| 7.2 | Cliente senza alert | Pannello Run › Runs on › Edit inputs | Sì |
| 7.3 | Entità a mano o tra candidati | Pannello Run › Runs on › Edit inputs | Sì |
| 8.7 | Tag Simulated / Dry run | Pannello Run, sopra i comandi di lancio; stato nella barra | Sì |
| 8.11 | Run interrotta: Resume, Check again | Fascia degli avvisi sotto la barra | Sì |
| 8.12 | Blocco interrotto: Re-run, Skip, Check in Shuffle | Card sotto la riga del blocco, nella timeline | Sì |
| 8.17 | Edit as new playbook | Pannello Run, nell'avviso "Viewing run…" | Sì |
| 9.6 | Withdraw | Card di approvazione sotto la riga del blocco, nella timeline | Sì |
| 9.7 | Dati cambiati, "Acknowledge and approve" | Stessa card | Sì |
| 9.8 | Host bloccato, "Open that run" | Stessa card | Sì |
| 9.9 | Approvata e in esecuzione, Refresh | Stessa card | Sì |
| 10.1 | Scheda Summary | Il risultato tiene Summary / Table / JSON; il log del blocco è l'interruttore Result / Log | Sì |
| 10.8 | Blocco precedente / successivo | Testata del blocco, pannello destro in Run | Sì |
| 10.9 | Pin | Testata del blocco, pannello destro in Run | Sì |

Altre scelte:

- Le decisioni (approvazione, prompt, recovery) non sono più nella configurazione del blocco: stanno solo nella timeline
  del pannello Run, sotto la riga del loro blocco. La coda Approvals resta l'elenco tra più run.
- In Run il canvas è in sola lettura: niente trascinamento, connessioni, aggiunte, incolla o Delete.
- La libreria è la pagina di partenza quando l'editor è vuoto. Ogni riga ha **Run** (apre in Run) ed **Edit** (apre in
  Build). Il trascinamento di una riga sul canvas non c'è più: un sub-playbook si aggiunge dal catalogo (riquadro Playbook).
- **History** è un pulsante nell'intestazione del pannello Run che apre l'elenco delle run in un popover (`RunHistory.vue`); una riga riapre la run.
- Le **barre di durata** (8.8) sono nella timeline del pannello Run, sotto il testo di ogni riga e sullo stesso asse dei
  tempi: una tacca per un blocco finito senza partire, nessuna barra se la run non ha una durata misurabile.
- La **run espansa** (pulsante nell'intestazione del pannello Run) mostra i passi a tutta larghezza, ognuno con il suo
  risultato e, se attende qualcuno, la sua decisione, accanto alla mappa del flusso (A5b, `RunFlowMap.vue`).
- **Approvals** è un pannello a destra sopra l'editor (resta `?view=approvals`): si chiude con Esc, con il suo pulsante
  o con un clic fuori.
- In fondo al catalogo c'è «Manage apps»; nella toolbar del canvas ci sono Undo e Redo (solo in Build).
- **Preview**: la libreria mostra nella colonna di destra (A1, `LibraryPreview.vue`) il flusso e i dettagli della riga scelta,
  in sola lettura, senza caricarlo nell'editor.
- Gli **avvisi sopra il canvas** (1.9) stanno in una riga, aperta da "Show"; restano per intero quelli gravi (una modifica
  forse avvenuta, una run interrotta, una lettura fallita).

## 1. Barra superiore e navigazione

| # | Funzione oggi | Codice | In A | Stato |
|---|---|---|---|---|
| 1.1 | Viste Editor / Apps / Approvals (segmento) | `TopBar` | Apps è una pagina (A7), Approvals un pulsante in barra (A6) | Sì |
| 1.2 | Badge delle approvazioni in attesa | `TopBar` | "Approvals 1" in barra | Sì |
| 1.3 | Badge separato dei prompt in attesa | `TopBar` | Stesso pulsante Approvals | Prevista |
| 1.4 | Nome del playbook modificabile nella barra | `TopBar` | Nome in barra, porta alla scheda Playbook (A3) | Sì |
| 1.5 | Chip dell'origine (template, salvato, nuovo) | `TopBar` | Barra | Prevista |
| 1.6 | Indicatore "Unsaved changes" | `TopBar` | "Saved 2 min ago" | Sì |
| 1.7 | Chip dell'alert: apre gli input della run; link alla pagina dell'alert | `TopBar`, `AlertLink` | "Runs on" (A4); link all'alert non disegnato | Parziale |
| 1.8 | Chip "cosa tocca la run" (host, modifiche con approvazione) | `TopBar` | "What a run touches" (A3), "What this run does" (A4) | Sì |
| 1.9 | Avvisi di sistema impilati: modalità simulata attiva, CoPilot Actions o sorgenti del catalogo non disponibili; "N more notices" | `TopBar`, `noticeStack.ts` | — | **Manca** |
| 1.10 | Menu ⋯: Validate playbook, Clear playbook, voci ripiegate | `TopBar` | Scheda Playbook (A3) | Sì |
| 1.11 | Barra che ripiega i comandi nel menu su finestre strette | `toolbarOverflow.ts` | A8 | Sì |
| 1.12 | Scorciatoie: Ctrl+S, Ctrl+Enter, Ctrl+` (debugger), ? (elenco scorciatoie) | `shortcuts.ts`, `ShortcutSheet` | Restano; Ctrl+` passa a Run; l'elenco non è disegnato | Prevista |
| 1.13 | Guardia sulle modifiche non salvate (cambio pagina, chiusura scheda) | `useBuilder.ts` | Invariata | Prevista |
| 1.14 | Link diretti: `?alert=`, `?view=apps&app=` | `useBuilder.ts`, `appsRoute.ts` | Da mantenere; con A la pagina di partenza è la libreria | Prevista |

## 2. Libreria

| # | Funzione oggi | Codice | In A | Stato |
|---|---|---|---|---|
| 2.1 | Aprire la libreria (barra, menu, canvas vuoto) | `LibraryPanel` | Pagina di partenza, "‹ Playbooks" (A1) | Sì |
| 2.2 | Schede Templates / Saved / Recent runs | `LibraryPanel` | Navigazione a sinistra (A1) | Sì |
| 2.3 | Ricerca | `LibraryPanel` | A1 | Sì |
| 2.4 | Gruppi di template apribili | `templateGroups.ts` | A1 | Sì |
| 2.5 | Template suggeriti per l'alert, con il motivo | `LibraryPanel` | "Suggested for this alert" (A1) | Sì |
| 2.6 | Descrizione More / Less | `LibraryPanel` | Preview (A1) | Sì |
| 2.7 | Cosa serve al template (Wazuh, Velociraptor, Shuffle) | `LibraryPanel` | "Wazuh needs setup" nella preview (A1) | Sì |
| 2.8 | Caricare un template o un playbook nell'editor | `LibraryPanel` | Edit (A1) | Sì |
| 2.9 | Eliminare un playbook salvato, con il motivo quando non è permesso | `LibraryPanel` | — | **Manca** |
| 2.10 | Recheck delle credenziali Shuffle sulla riga | `ShuffleCredentialRecheck` | Riga di A1 | Prevista |
| 2.11 | Recent runs: aprire la run, copiare l'id | `LibraryPanel` | "Recent runs" (A1), History (A4b), Copy id (A5c) | Sì |
| 2.12 | Recent runs: segni Simulated e Interrupted | `LibraryPanel` | Righe di A4b | Prevista |
| 2.13 | Lettura fallita o elenco non aggiornato: Retry | `LibraryLoadNote` | A1 | Prevista |

## 3. Impostazioni e salvataggio

| # | Funzione oggi | Codice | In A | Stato |
|---|---|---|---|---|
| 3.1 | Nome, descrizione, tag, scope o cliente | `PlaybookSettings` | Scheda Playbook (A3) | Sì |
| 3.2 | Dati in sola lettura: origine, blocchi, creato da, aggiornato, usato come sub-playbook | `PlaybookSettings` | Scheda Playbook (A3) | Prevista |
| 3.3 | Save; diventa "Save as copy" quando il playbook non è modificabile | `TopBar` | Save in barra (A2) | Sì |
| 3.4 | Save as copy: dialogo con nome e scope, note per playbook condivisi o di altri | `TopBar` | "Save as copy" (A3); dialogo non disegnato | Parziale |
| 3.5 | Export JSON | `TopBar` | A3 | Sì |
| 3.6 | Clear playbook | `TopBar` | A3 | Sì |
| 3.7 | Validate manuale, più la validazione automatica | `IssuesPanel` | "Validate again" (A3) | Sì |
| 3.8 | Problemi: gruppi per blocco, comprimi, vai al blocco, segno sul nodo | `IssuesPanel`, `PlaybookNode` | "Issues" con "Go to block" (A3) | Sì |
| 3.9 | Problemi: stati "controllato / in parte / altrove", recheck credenziali Shuffle | `IssuesPanel` | A3 | Prevista |

## 4. Canvas

| # | Funzione oggi | Codice | In A | Stato |
|---|---|---|---|---|
| 4.1 | Selezionare, trascinare, selezione multipla (Ctrl/Cmd+clic), riquadro (Shift+trascina) | `ResponseBuilder` | Canvas invariato | Sì |
| 4.2 | Collegare i blocchi dalle maniglie, con controllo della connessione | `useBuilder.ts` | Canvas invariato | Sì |
| 4.3 | "+" sul nodo e su Start: menu dei tipi di blocco | `PlaybookNode`, `TerminalNode`, `BlockMenu` | "+" porta al catalogo (A2) | Sì |
| 4.4 | Sulla connessione: inserire un blocco, eliminarla | `PlaybookEdge` | Canvas invariato | Sì |
| 4.5 | Trascinare un'azione dal catalogo sul canvas | `useBlockPlacement.ts` | Canvas invariato | Sì |
| 4.6 | Percorso "Run on failure": una connessione trascinata dalla maniglia del nodo | `PlaybookNode`, `failurePaths.ts` | A2 lo mostra come menu "If it fails" | **Da correggere** |
| 4.7 | Doppio clic o Enter sul nodo: apre la configurazione | `useBuilder.ts` | Pannello destro (A2) | Sì |
| 4.8 | Pulsante sul nodo: "View results" o apri la decisione | `PlaybookNode` | In Run il clic apre il risultato (A5) | Sì |
| 4.9 | Sul nodo: Show more / less, nota, stato, avviso "may not run" | `PlaybookNode` | Canvas invariato | Prevista |
| 4.10 | Auto-arrange (Ctrl+Shift+F) | `CanvasToolbar` | "Tidy" (A2) | Sì |
| 4.11 | Direzione del layout: verticale o orizzontale | `CanvasToolbar` | — | **Manca** |
| 4.12 | Zoom −/+, percentuale, Fit (Shift+1) | `CanvasToolbar` | A2 | Sì |
| 4.13 | Mostrare o nascondere i data link | `CanvasToolbar` | — | **Manca** |
| 4.14 | Go to block: ricerca per nome (tasto G) | `CanvasToolbar` | — | **Manca** |
| 4.15 | Undo / Redo | `history.ts` | Pulsanti Undo e Redo (A2) | Sì |
| 4.16 | Copia / incolla blocchi, Delete, frecce in ordine di run, Esc | `shortcuts.ts`, `paste.ts` | Canvas invariato | Sì |
| 4.17 | Canvas vuoto: "Add your first block", "Start from a template" | `ResponseBuilder` | Canvas | Prevista |
| 4.18 | Attesa della libreria dei blocchi | `ResponseBuilder` | Canvas | Prevista |
| 4.19 | Run non disegnabile: "Open the Debugger", "Edit as new playbook" | `ResponseBuilder` | — | **Manca** |
| 4.20 | Stato della run sul canvas: stato dei blocchi, connessioni percorse | `PlaybookNode`, `PlaybookEdge` | A5 | Sì |
| 4.21 | Pannelli: ripiegare a binario, flottanti su finestre strette | `ResizablePane` | "«" (A2), A8 | Sì |
| 4.22 | Pannelli: ridimensionare trascinando il bordo | `PaneResizeHandle` | Non disegnato | Prevista |

## 5. Catalogo (Add block)

| # | Funzione oggi | Codice | In A | Stato |
|---|---|---|---|---|
| 5.1 | Tipi di blocco: Action, Playbook, Utility (Extract, Merge, Join), Filter, Decision, Format, Prompt; tasti 1–8 | `blockMenu.ts`, `AppsBrowser` | Riquadri in cima al catalogo (A2) | Sì |
| 5.2 | Ricerca (Ctrl+B o /) | `AppsBrowser` | A2 | Sì |
| 5.3 | By app / By action | `AppsBrowser` | A2 | Sì |
| 5.4 | Filtri: sistema operativo, rischio, solo preferiti, solo disponibili, Clear filters | `AppsBrowser` | "Filters ▾", Favourites (A2) | Sì |
| 5.5 | Densità delle descrizioni | `AppsBrowser` | "Filters ▾" | Prevista |
| 5.6 | App espandibili con lo stato (Ready, Needs setup) | `CatalogRow` | A2 | Sì |
| 5.7 | App: Retry, "Open Start · run inputs" quando serve il cliente | `CatalogRow` | A2 | Prevista |
| 5.8 | Azione: aggiungere con "+", doppio clic o trascinando | `CatalogRow` | A2 | Sì |
| 5.9 | Azione: preferito ★, descrizione, passi del workflow Shuffle | `CatalogRow` | A2 | Prevista |
| 5.10 | "Add after <blocco>": aggiunta dopo il blocco scelto, con annulla | `AppsBrowser` | A2 | Prevista |
| 5.11 | Documentazione dell'azione nel catalogo: input, output, Copy identifier, Copy datapath, Add to playbook, Add after, ★ | `ActionDoc` | Disegnata solo nella pagina Apps (A7) | Parziale |
| 5.12 | Aggiornamento del catalogo (Refresh) | `CatalogFreshness` | A2 | Prevista |

## 6. Configurazione del blocco

| # | Funzione oggi | Codice | In A | Stato |
|---|---|---|---|---|
| 6.1 | Schede Configure / Info / Advanced | `BlockConfig` | Pannello destro (A2): un solo pannello con menu ⋯ | Prevista |
| 6.2 | Duplicate, Delete | `BlockConfig` | A2 | Sì |
| 6.3 | Rinomina, Close | `BlockConfig` | A2 | Prevista |
| 6.4 | Change action, con conferma se si perdono impostazioni | `BlockConfig` | A2 | Prevista |
| 6.5 | Velociraptor: filtro per sistema operativo, scelta dell'artifact, parametri | `BlockConfig` | A2 | Prevista |
| 6.6 | CoPilot Action: filtro per tecnologia, scelta, parametri | `BlockConfig` | A2 | Prevista |
| 6.7 | Sub-playbook: scelta del playbook | `BlockConfig` | A2 | Prevista |
| 6.8 | Shuffle: workflow, credenziale, runner, chiave del datastore, stati, setup delle credenziali | `BlockConfig` | A2 | Prevista |
| 6.9 | Parametri: valore, bind / unbind, argomenti extra, Show optional | `BlockConfig` | A2, un campo d'esempio | Parziale |
| 6.10 | Binding: da alert o input, da output di un blocco, valore scritto | `BindingField` | "Alert · asset › hostname" (A2) | Parziale |
| 6.11 | Datapath picker: campo, lista intera, primo elemento, "run once per item", risultato di un passo, percorso scritto a mano | `DatapathPicker` | A2 | Prevista |
| 6.12 | Binding opzionale: interruttore, default, Clear optional settings | `OptionalBindingControl` | A2 | Prevista |
| 6.13 | Campi propri di Decision, Filter, Format, Prompt, Extract, Merge, Join | `BlockConfig` | A2 | Prevista |
| 6.14 | Info: nome, "Use auto name", note, id del blocco con copia, documentazione dell'azione | `BlockConfig` | A2 | Prevista |
| 6.15 | Advanced: loop su una lista (Choose / Change the list, Stop looping) | `BlockConfig` | A2 | Prevista |
| 6.16 | Advanced: connessioni in uscita con il loro ramo, elimina connessione | `BlockConfig` | A2 | Prevista |
| 6.17 | Output del blocco per i blocchi successivi | `BlockConfig` | "Output, for later blocks" (A2) | Sì |
| 6.18 | Nota sugli input non fidati | `UntrustedInputsNote` | A2 | Prevista |

## 7. Input della run (blocco Start)

| # | Funzione oggi | Codice | In A | Stato |
|---|---|---|---|---|
| 7.1 | Alert caricato: riepilogo, Clear alert | `RunInputsPanel` | "Runs on" con Change (A4), Clear (A1) | Sì |
| 7.2 | Cliente: scelta quando non c'è un alert, Retry | `RunInputsPanel` | A4 mostra solo il cliente letto dall'alert | **Manca** |
| 7.3 | Entità (host, user, IP…): scriverle a mano, scegliere tra i candidati dell'alert | `RunInputsPanel` | A4 mostra solo i valori letti dall'alert | **Manca** |
| 7.4 | "Test against alert #": numero e Load | `DebuggerPanel` | Change (A4) | Sì |

## 8. Lancio e run

| # | Funzione oggi | Codice | In A | Stato |
|---|---|---|---|---|
| 8.1 | Launch, con il controllo dei problemi prima di partire | `TopBar` | A4 | Sì |
| 8.2 | Dry run (Ctrl+Enter) | `TopBar`, `DebuggerPanel` | A4 | Sì |
| 8.3 | Cancel run | `TopBar`, `DebuggerPanel`, `NodeCards` | A5 | Sì |
| 8.4 | Stato della run e avanzamento "n di m" | `runState.ts` | Chip in barra e timeline (A5) | Sì |
| 8.5 | Pannello End: stato, id con copia, lanciata da, alert, inizio e fine, motivo della fine | `BuildPane` | A5, A5b, A5c; inizio, fine e motivo non disegnati | Parziale |
| 8.6 | Esito del dry run: "would run", rifiutato | `BuildPane` | A5 | Prevista |
| 8.7 | Tag Simulated, Dry run, "a change may have run live" | `DebuggerPanel` | — | **Manca** |
| 8.8 | Timeline: passi con stato, durata, frase del blocco, selezione; barre di durata | `RunTimeline` | A5; barre non disegnate | Parziale |
| 8.9 | Run in attesa: rilettura ogni 30 s, Refresh, contatto perso | `RunWaitingBanner` | Chip in barra | Prevista |
| 8.10 | Run non più leggibile da questo analista | `RunUnavailableNotice` | A5 | Prevista |
| 8.11 | Run interrotta: avviso con i blocchi coinvolti, Resume, Check again | `RunRecoveryBanner` | — | **Manca** |
| 8.12 | Blocco interrotto o in errore: Re-run, Skip, Check in Shuffle | `RecoveryCard` | — | **Manca** |
| 8.13 | Post summary; stato "posted by" | `TopBar`, `BuildPane` | In fondo alla timeline (A5, A5b) | Sì |
| 8.14 | Post summary: conferma, perché il commento è visibile al cliente | `summaryPost.ts` | Non disegnata | Prevista |
| 8.15 | Sub-playbook: run interne e loro blocchi | `SubplaybookInner` | A5 | Prevista |
| 8.16 | Cronologia: run recenti, run più vecchie, Retry | `RunHistory`, `RunHistoryMore` | History (A4b), popover | Sì |
| 8.17 | Riaprire una run passata; "Edit as new playbook" | `DebuggerPanel` | Open (A4b); "Edit as new playbook" senza posto | **Manca** |
| 8.18 | Aprire il debugger (pulsanti e Ctrl+`) | `BuildPane` | Modalità Run | Sì |

## 9. Prompt e approvazioni nella run

| # | Funzione oggi | Codice | In A | Stato |
|---|---|---|---|---|
| 9.1 | Prompt: domanda, opzioni, risposta | `NodeCards` | Nella timeline (A5); l'esempio è già risposto | Parziale |
| 9.2 | Approvazione: "Approve & run", Deny | `ApprovalCard` | A5, A6 | Sì |
| 9.3 | Scadenza, testo guida, elenco degli input non fidati | `ApprovalCard` | Scadenza in A5; il resto non disegnato | Parziale |
| 9.4 | Motivo della decisione | `DecisionReasonField` | Dietro "Approve…" | Prevista |
| 9.5 | Conferma su asset critico: ridigitare l'hostname | `ResponseBuilder` | Dietro "Approve…" | Prevista |
| 9.6 | Withdraw della propria richiesta | `ApprovalCard` | — | **Manca** |
| 9.7 | Dati cambiati dopo la richiesta: tabella "quando accodato / ora", "Acknowledge and approve" | `ApprovalCard` | — | **Manca** |
| 9.8 | Host bloccato da un'altra run: "Open that run"; modalità endpoint cambiata | `ApprovalCard` | — | **Manca** |
| 9.9 | Approvata e in esecuzione: stato, contatto perso, Refresh | `ApprovalCard` | — | **Manca** |
| 9.10 | Bersaglio registrato dell'approvazione (anche Shuffle e datastore) | `ShuffleApprovalTarget`, `ShuffleDatastoreTarget` | "Target, as recorded" (A6) | Sì |

## 10. Risultati del blocco

| # | Funzione oggi | Codice | In A | Stato |
|---|---|---|---|---|
| 10.1 | Schede Summary / Table / JSON | `ResultViewer` | A5 mostra Table / JSON / Inputs / Log: manca Summary | **Da correggere** |
| 10.2 | Stato del blocco in testata | `DataPanel` | A5 | Sì |
| 10.3 | Tabella: scelta della lista, colonne (All / None), Copy e Download CSV, Copy e Download JSON | `ResultTable` | "Export CSV" e Copy (A5) | Parziale |
| 10.4 | JSON: albero, Copy value, Copy datapath | `JsonTree` | A5 | Prevista |
| 10.5 | Open full view | `ResultViewer` | A5 | Prevista |
| 10.6 | Avvisi: caratteri nascosti con Find, risultato troncato | `ResultViewer` | A5 | Prevista |
| 10.7 | Risultati Shuffle: riepilogo con copia dell'execution id, passi, righe per elemento, tentativi precedenti, run recenti, file (contenuto, sha256) | `ShuffleRunSummary` e simili | A5 | Prevista |
| 10.8 | Blocco precedente / successivo in ordine di run | `DataPanel` | — | **Manca** |
| 10.9 | Pin: tenere un blocco mentre la selezione cambia | `DataPanel` | — | **Manca** |
| 10.10 | Ingrandire il pannello dati | `DataPanel` | Expand (A5b) | Sì |

## 11. Log e debugger

| # | Funzione oggi | Codice | In A | Stato |
|---|---|---|---|---|
| 11.1 | Scheda Logs: log del blocco selezionato | `DebuggerPanel` (variante `logs`) | Scheda Log del risultato (A5) | Sì |
| 11.2 | Debugger: log di tutta la run, filtri All / Selected / Problems | `DebuggerPanel` | Scheda "Run log" (A5c); Selected coincide con la scheda Log | Sì |
| 11.3 | Ricerca, Wrap, Follow, Copy log, Download .log, Download run .json | `DebuggerPanel` | A5c | Sì |
| 11.4 | Voce di log: espandere (frase, input ricevuti, output con Copy value e Copy datapath); il clic seleziona il blocco | `DebuggerPanel` | A5c; voce espansa non disegnata | Parziale |
| 11.5 | Id della run con Copy; "Write-backs act on…" | `DebuggerPanel` | A5c | Sì |

## 12. Coda Approvals

| # | Funzione oggi | Codice | In A | Stato |
|---|---|---|---|---|
| 12.1 | Schede "Waiting for me" / "I requested" | `ApprovalsQueue` | A6 | Sì |
| 12.2 | Refresh, Retry, avviso di elenco parziale | `ApprovalsQueue` | Refresh (A6) | Sì |
| 12.3 | Card di approvazione in coda, con le stesse azioni | `ApprovalsQueueItem` | A6 | Sì |
| 12.4 | Prompt in coda: risposta | `PromptQueueItem` | A6 | Prevista |
| 12.5 | Open run | `ApprovalsQueueItem` | A6 | Sì |
| 12.6 | Motivo della quarantena (facoltativo, scritto nelle impostazioni del blocco) | `NodeCards` | "Reason" (A6) | Sì |

## 13. Apps

| # | Funzione oggi | Codice | In A | Stato |
|---|---|---|---|---|
| 13.1 | Schede All apps / Ready / Needs setup, card con lo stato | `AppsPage` | A7 | Sì |
| 13.2 | Sezione "Any tool" | `AppsPage` | A7 | Prevista |
| 13.3 | Scheda dell'app: stato, Retry, azioni, documentazione, Add to playbook | `AppsPage`, `ActionDoc` | A7 | Sì |
| 13.4 | Shuffle Library: filtri, anteprima, Activate, Remove con conferma, Load more | `ShuffleLibrary` | Scheda dell'app Shuffle (A7) | Prevista |
| 13.5 | Shuffle Usecases: "Use template", apri lo starter, "Read again" | `ShuffleUsecases` | Scheda dell'app Shuffle (A7) | Prevista |
| 13.6 | Shuffle Notifications: elenco, dettagli, copia dell'id, Refresh | `ShuffleNotifications` | Scheda dell'app Shuffle (A7) | Prevista |
| 13.7 | Shuffle Datastore: categorie, chiavi, Load more, usa la chiave nel blocco | `ShuffleDatastoreBrowser` | Scheda dell'app Shuffle (A7) | Prevista |
| 13.8 | Shuffle Files: namespace, limite, copia sha256, usa il file nel blocco, Load more | `ShuffleFilesBrowser` | Scheda dell'app Shuffle (A7) | Prevista |

## Funzioni nuove in A

Non esistono oggi e non contano nella copertura: anteprima dello schema senza aprirlo (A1), "Run" dalla riga della
libreria (A1), filtri della cronologia per playbook, alert e autore (A4b), run espansa a tutta pagina (A5b), scheda
"Inputs" del risultato con gli input risolti prima del lancio (A4), ricerca nelle app (A7).

## Come è stato fatto il controllo

- Inventario dal codice di `frontend/src/components/responseBuilder/` e `frontend/src/views/responseBuilder/`:
  tutti gli handler dei template (`@click`, `@update:value`, `@select`, eventi di Vue Flow), le voci dei menu di
  `TopBar`, le scorciatoie di `shortcuts.ts` e l'elenco di ciò che `useBuilder.ts` espone ai componenti.
- Confronto con il testo delle schermate A pubblicate nell'artifact.
- Limiti: i campi propri di ogni tipo di blocco (6.5–6.8, 6.13) sono raggruppati per tipo, non elencati uno per uno;
  i testi di errore e gli stati di caricamento non sono voci a sé.

Per rifare l'inventario degli handler:

```bash
cd frontend/src/components/responseBuilder
grep -c -E '@click|@update:value|@select|@keydown' *.vue | sort -t: -k2 -rn
```
