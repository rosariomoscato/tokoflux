# Tokoflux 0.2.0

Monitor dell’inferenza locale / Local inference monitor

![Screenshot di Tokoflux](screenshots/tokoflux.jpg)

## Avvio su Windows 11

1. Estrai tutto lo ZIP in una cartella, per esempio `Documenti\Tokoflux`.
2. Avvia Ollama come al solito e lascia l’app aperta. Se vuoi solo consultare lo storico, puoi lasciare Ollama spento.
3. Fai doppio clic su **Avvia-Tokoflux.cmd** (oppure, per un'icona sul desktop, esegui una volta **Installa-Tokoflux.cmd**). Tokoflux apre `http://127.0.0.1:8765`. Se lo apri di nuovo, riutilizza il server esistente.
4. In **Benchmark** seleziona i modelli, scegli **A caldo** o **A freddo**, poi premi **Esegui prova**. I risultati si salvano automaticamente.
5. Per fermare Tokoflux premi **Spegni** in alto a destra nell'app: la finestra del launcher si chiude da sola.

**Disinstallare:** esegui **Disinstalla-Tokoflux.cmd**. Rimuove il collegamento dal desktop, poi ti chiede se eliminare anche lo storico/dati (`%LOCALAPPDATA%\Tokoflux`) e la cartella dell'app.

Serve `uv` nel PATH. Il launcher usa Python 3.12 (lo stesso ambiente usato durante la prova OpenCode). Se Python 3.12 non è già nella cache di uv, il primo avvio può richiedere Internet per installarlo. Il frontend è precompilato: per l’uso non servono Node, npm o modelli aggiuntivi.

**Dati:** `%LOCALAPPDATA%\Tokoflux\history.sqlite3`. Tokoflux salva le metriche e non conserva il testo generato. Lingua e tema si conservano nel profilo del browser. Il server ascolta solo su questo PC e usa Ollama su `127.0.0.1:11434`.

**PWA (facoltativa):** con il launcher attivo, apri la stessa pagina in Edge e usa **App → Installa questo sito come app** nel menu del browser. La finestra dedicata richiede comunque il launcher attivo per leggere SQLite o lanciare benchmark.

## Setup via GitHub / Installazione da GitHub

Per preparare Tokoflux da GitHub in un solo comando (prima installazione o ripristino, ad esempio dopo aver svuotato la cartella locale):

1. Scarica il repository da GitHub (ZIP oppure `git clone https://github.com/rosariomoscato/tokoflux.git`) ed estrailo in una cartella.
2. Esegui una volta **Setup-Tokoflux.cmd**. Lo script controlla i prerequisiti (`git`, `node`/`npm`, `uv`), quindi clona (o aggiorna con `git pull`) il repository in `%USERPROFILE%\Tokoflux`, ricompila il frontend e avvia Tokoflux.

La cartella di destinazione è configurabile con il parametro `-Target` di `Setup-Tokoflux.ps1` (es. `Setup-Tokoflux.ps1 -Target C:\altro\percorso`). Se la cartella esiste già ma non è un repository Tokoflux, lo script si ferma con un avviso senza eliminare né sovrascrivere nulla. Serve `node`/`npm` solo per la compilazione del frontend; lo script non elimina mai dati esistenti.

To set Tokoflux up from GitHub in one command (first install or recovery, e.g. after wiping the local folder): download the repository from GitHub (ZIP or `git clone`) and extract it, then run **Setup-Tokoflux.cmd** once. It checks for `git`, `node`/`npm` and `uv`, then clones (or `git pull`s) the repo into `%USERPROFILE%\Tokoflux`, rebuilds the frontend and launches Tokoflux. Pass `-Target` to `Setup-Tokoflux.ps1` to choose a different folder; if the folder already exists but is not a Tokoflux repository it stops with a warning and deletes or overwrites nothing.

## Misure / Measures

- I modelli partono in sequenza sullo stesso prompt, con un contesto configurabile (2.048–32.768 token, predefinito 8.192) e un limite di 2.048 token generati. Una prova segnala il raggiungimento del limite nel confronto.
- Ogni prova ripete la misura **più volte per modello** (predefinito 3, al massimo 5) e mostra la **mediana** con l'intervallo **min–max**: il risultato è più affidabile di un singolo campione. Le singole ripetizioni restano consultabili nello storico.
- **A caldo** precarica il modello prima di avviare il cronometro. **A freddo** scarica il modello dalla memoria prima della prova; la cache del sistema operativo può comunque conservare dati dell’SSD.
- Il **primo token** è il primo frammento di risposta o ragionamento ricevuto in streaming. Il **tempo totale** è misurato dal server Tokoflux. I token/s provengono dai conteggi e dai tempi di Ollama. A caldo, la cache del prompt può incidere sulla misura.
- La **quota del modello sulla GPU** rappresenta la memoria del modello allocata sulla GPU secondo Ollama. Il carico istantaneo della Radeon è una misura diversa.
- Il **tempo di caricamento** è il tempo impiegato da Ollama a caricare il modello in memoria (`load_duration`), registrato a ogni ripetizione: a caldo è in genere quasi nullo perché il modello è già caricato, a freddo comprende il caricamento dal disco.
- I **token del prompt in cache** indicano quanti token del prompt Ollama ha riusato dalla cache (`prompt_eval_cached_count`) invece di rivalutarli; sono 0 quando la cache è vuota. Le versioni di Ollama che non espongono questo contatore lasciano il campo vuoto.
- Il **contesto** è la lunghezza di contesto con cui Ollama ha effettivamente caricato il modello (`context_length` da `/api/ps`); può essere inferiore al valore richiesto se il modello o la GPU impongono un limite.
- La **correttezza** esegue i test generati dal modello in un processo Python separato (`python -I`, timeout di 10 s, ambiente minimale, cartella temporanea): ogni prova riporta quanti test passano (es. 4/4) e un esito «corretto / errato / errore». Viene salvato solo l’esito, mai il testo generato. **Attenzione:** non è una sandbox di sicurezza (vedi [Limiti della verifica di correttezza](#limiti-della-verifica-di-correttezza--correctness-check-limits)).
- Tokoflux esegue le prove in locale tramite Ollama e salva le metriche di ogni ripetizione (velocità, tempi, quota GPU, contesto, token in cache); non conserva il testo generato e non intercetta le richieste fatte da altri programmi.
- In **Benchmark** puoi incollare un prompt personalizzato (o ripristinare quello predefinito). Un prompt personalizzato viene misurato solo sulla velocità, senza verifica di correttezza; resta in memoria e non viene salvato nello storico.
- Puoi anche incollare **più prompt, uno per riga** (fino a 8): vengono eseguiti in sequenza su ogni modello e nello storico ogni risultato è etichettato con il numero del prompt (0 = predefinito, 1…N = prompt personalizzato), così puoi distinguerli. Il testo dei prompt non viene mai salvato.
- Durante una prova puoi **annullarla**: il pulsante «Esegui prova» diventa «Annulla prova» e interrompe il benchmark al termine della ripetizione in corso, conservando i risultati già salvati. Puoi avviare subito una nuova prova.

**English**

- Models run in sequence on the same prompt, with a configurable context (2,048–32,768 tokens, default 8,192) and a 2,048-token generation limit. A run flags when the limit is reached in the comparison.
- Each run repeats the measurement **several times per model** (3 repeats by default, max 5) and shows the **median** with the **min–max** spread: more reliable than a single sample. Individual repeats remain available in history.
- **Warm** preloads the model before starting the clock. **Cold** unloads the model from memory before the run; the OS cache may still keep SSD data.
- **Time to first token** is the first response or reasoning chunk received in streaming. **Total time** is measured by the Tokoflux server. Tokens/s come from Ollama's counts and timings. When warm, the prompt cache can affect the measurement.
- **Model share on GPU** is the model memory allocated on the GPU according to Ollama. Instantaneous Radeon load is a different measure.
- **Load time** is how long Ollama takes to load the model into memory (`load_duration`), recorded on every repeat: warm runs are usually near zero because the model is already loaded, while cold runs include loading from disk.
- **Cached prompt tokens** are how many prompt tokens Ollama reused from cache (`prompt_eval_cached_count`) instead of evaluating them again; they are 0 when the cache is empty. Ollama versions that do not expose this counter leave the field empty.
- **Context** is the context length with which Ollama actually loaded the model (`context_length` from `/api/ps`); it can differ from the requested value when the model or the GPU caps it.
- **Correctness** runs the model-generated tests in a separate Python process (`python -I`, 10 s timeout, minimal environment, temp folder): each run reports how many tests pass (e.g. 4/4) and a verdict (correct / wrong / error). Only the verdict is saved, never the generated text. **Warning:** this is not a security sandbox (see [Correctness check limits](#limiti-della-verifica-di-correttezza--correctness-check-limits)).
- Tokoflux runs benchmarks locally through Ollama and stores each repeat's metrics (speed, timings, GPU share, context, cached tokens); it never keeps the generated text and does not intercept requests made by other programs.
- In **Benchmark** you can paste a custom prompt (or restore the default). A custom prompt is measured on speed only, with no correctness check; it stays in memory and is not saved to history.
- You can also paste **several prompts, one per line** (up to 8): they run in sequence on every model and each result is tagged in history with its prompt number (0 = default, 1…N = custom prompt) so you can tell them apart. Prompt text is never saved.
- While a benchmark runs you can **cancel it**: the **Run benchmark** button becomes **Cancel run** and stops the benchmark at the end of the current repeat, keeping the results already saved. You can start a new run right away.

## Limiti della verifica di correttezza / Correctness check limits

La verifica di correttezza **non è una sandbox di sicurezza**. Il codice generato dai modelli viene eseguito sul tuo computer con i tuoi privilegi: può ancora leggere o scrivere i file a cui hai accesso e aprire connessioni di rete; quando è attivo il Job Object di Windows, non può più avviare altri processi (il Job Object vieta al codice di creare processi figlio e termina quelli già avviati quando la prova finisce; se non è disponibile, la verifica gira senza questo limite e Tokoflux lo segnala nel risultato). Tokoflux applica solo un timeout di 10 s, un ambiente minimale, una cartella temporanea e la modalità `-I` di Python, e non salva mai il testo generato. Usa modelli di cui ti fidi e non considerare la correttezza un confine di sicurezza.

The correctness check **is not a security sandbox**. Model-generated code runs on your computer with your privileges: it can still read or write files you can access and open network connections; when the Windows Job Object applies, it can no longer start other processes (the Job Object forbids the code from spawning child processes and kills any it started when the run ends; when it is unavailable the check runs without that limit and Tokoflux says so in the result). Tokoflux only applies a 10 s timeout, a minimal environment, a temp working directory and Python's `-I` mode, and never saves the generated text. Use models you trust and do not treat correctness as a security boundary.

## Novità 0.1.1 / What’s new in 0.1.1

- Pannello **Guida/Help** in alto (non blocca il benchmark) e pannello **Mostra il prompt** in Benchmark, entrambi con **Copia**. Il prompt è letto dal server come unica fonte e resta in inglese.
- Footer con versione, autore **Rosario Moscato** (https://rosmoscato.xyz) e claim «handcrafted by a human, upgraded by agents».
- In **Ultima prova** puoi selezionare un modello dell’ultimo benchmark (primo per default) e **Confronta** mostra serie distinte e le differenze tra i risultati dello stesso benchmark.
- Ogni nuovo benchmark salva un **ID di sessione** e l’ordine dei modelli. Lo storico SQLite esistente resta leggibile; i risultati senza ID restano consultabili senza raggrupparli.
- **Contesto configurabile** nel Benchmark per ridurre la memoria usata. Una soglia **Memoria GPU** avvisa quando due modelli insieme la superano. La Guida spiega come limitare la GPU con `OLLAMA_NUM_GPU`/`OLLAMA_MAX_VRAM` in caso di errori ROCm su iGPU AMD.
- In **Ultima prova**, **Confronta** mostra i modelli uno contro l’altro con un grafico a barre animato e l’indicazione del vincitore (la tabella di dettaglio resta nel Benchmark).
- **Pulisci storico** (solo i risultati) e **Resetta app** (storico + preferenze, riparte da zero) nella sezione Storico.

## Novità 0.2.0 / What’s new in 0.2.0

- Asse della **qualità**: Tokoflux ora esegue il codice e i casi `unittest` generati dal modello in un processo separato con isolamento limitato e mostra la correttezza accanto alla velocità. In **Ultima prova**, nel **Confronto** e nello **Storico** compare un badge (es. ✓ 4/4), e la correttezza contribuisce al calcolo del vincitore.
- Il processo di verifica usa `python -I` (modalità isolata) con timeout di 10 s, ambiente minimale e cartella temporanea; il testo generato non viene mai scritto su disco né conservato: si salva solo l’esito (passati/totali, esito corretto/errato/errore). Non è una sandbox di sicurezza: vedi [Limiti della verifica di correttezza](#limiti-della-verifica-di-correttezza--correctness-check-limits).
- Le risposte non eseguibili (errore di sintassi, timeout, testo non-codice) sono distinte dai test falliti e non interrompono mai il benchmark.
- Ogni prova ripete la misura **più volte per modello** (3 ripetizioni di default, al massimo 5) e mostra la **mediana** con l’intervallo **min–max**, più affidabile di un singolo campione. / Each run repeats the measurement **several times per model** (3 repeats by default, max 5) and shows the **median** with the **min–max** spread, more reliable than a single sample.
- **Prompt personalizzato** in Benchmark: misurato solo sulla velocità, resta in memoria e non viene salvato nello storico. / **Custom prompt** in Benchmark: speed-only, kept in memory and never saved to history.

## English quick start

Extract the ZIP, start Ollama, then double-click **Avvia-Tokoflux.cmd** (or run **Installa-Tokoflux.cmd** once to get a desktop icon). Keep the launcher window open, or stop Tokoflux anytime with the **Shut down** button in the top-right corner. To uninstall, run **Disinstalla-Tokoflux.cmd**: it removes the desktop icon and, if you confirm, the data (`%LOCALAPPDATA%\Tokoflux`) and the app folder. `uv` must be on the PATH. The launcher uses Python 3.12 (the same environment used during the OpenCode trial). If Python 3.12 is not already in uv's cache, the first launch may need Internet to install it. The included frontend build needs no Node.js at runtime. Select English in the toolbar. You can paste a custom prompt in Benchmark (or reset it to the default): it stays in memory and is never saved to history. Runs are stored locally under `%LOCALAPPDATA%\Tokoflux`. While a benchmark runs you can cancel it with the **Cancel run** button: it stops at the next repeat, keeps the results already saved, and lets you start a new run right away. The Edge-installed app still needs the launcher running. To set up from GitHub in one command, run **Setup-Tokoflux.cmd** once: it clones (or updates) the repo into `%USERPROFILE%\Tokoflux`, rebuilds the frontend and launches.

## Sviluppo / Development

Python 3.12, SQLite, React, TypeScript, Vite, Tailwind, shadcn/ui button and Recharts.

La versione è dichiarata in tre punti — `server.py` (`VERSION`), `frontend/package.json` (`version`) e il titolo di questo README — e va aggiornata in ognuno di essi; il frontend non dichiara una costante propria e mostra la versione fornita dal server tramite `GET /api/health`. / The version lives in three places — `server.py` (`VERSION`), `frontend/package.json` (`version`) and this README's title — and must be bumped in all of them together; the frontend does not declare its own constant and shows the version provided by the server via `GET /api/health`.

```powershell
cd frontend
npm ci
npm run build
cd ..
uv run --no-project --python 3.12 server.py
```

Per eseguire il server senza aprire il browser, aggiungi `--no-browser`.

### Test / Tests

Dalla radice del repository / From the repository root:

| Suite | Comando / Command | Descrizione / Description |
| --- | --- | --- |
| Backend | `uv run --no-project --python 3.12 test_server.py` | Convalida, benchmark e salvataggio/storico / Validation, benchmark and save/history |
| Frontend | `cd frontend` → `npm test` | Helper di correttezza, troncamento e selezione modelli / Correctness, truncation and model-selection helpers |
| Setup | `powershell -NoProfile -ExecutionPolicy Bypass -File test_setup.ps1` | Script Setup-Tokoflux.ps1/.cmd, senza rete e non distruttivo / Setup-Tokoflux.ps1/.cmd, offline and non-destructive |

Il test del frontend richiede `npm ci` (vedi sopra) e un Node recente: 23.6+, oppure 22.6+ con `--experimental-strip-types`. / The frontend test needs `npm ci` (see above) and a recent Node: 23.6+, or 22.6+ with `--experimental-strip-types`.

## Licenza / License

[MIT](LICENSE) © 2026 Rosario Moscato
